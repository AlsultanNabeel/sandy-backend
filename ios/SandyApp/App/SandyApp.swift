import CoreSpotlight
import OSLog
import SwiftUI
import UIKit
#if canImport(GoogleSignIn)
import GoogleSignIn
#endif

/// The launch, and the APNs device token handed to NotificationManager.
final class AppDelegate: NSObject, UIApplicationDelegate {
    /// A session is kept on this phone; a test answers for it.
    var hasSession: () -> Bool = { APIClient(baseURL: Backend.currentURL).token != nil }

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        // A banner button or a silent push can launch the app with no screen: the notification
        // delegate and the buttons' category are set before this returns, and a kept session
        // lets what they schedule go through.
        let notes = NotificationManager.shared
        if hasSession() { notes.sessionBegan() }
        // No call runs at launch: clear any call Live Activity a killed run left behind.
        CallLiveActivity.endStale()
        return true
    }

    /// Upright, except while Sandy's browser is on show (`Orientation`).
    func application(_ application: UIApplication,
                     supportedInterfaceOrientationsFor window: UIWindow?) -> UIInterfaceOrientationMask {
        MainActor.assumeIsolated { Orientation.allowed }
    }

    func application(_ application: UIApplication,
                     didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        NotificationManager.shared.handleDeviceToken(deviceToken)
    }

    /// The server's silent push (`{"sync": "schedules"}`): a reminder changed away from this
    /// phone (the robot, chat, another phone), so the reminders are fetched and scheduled
    /// here, and the server hears which this phone now rings. `{"sync": "tasks"}`: a task
    /// changed anywhere, or one found something, so an open Tasks screen reloads. `{"sync":
    /// "skills"}`: a skill changed by talk or on another phone, so an open Skills screen reloads.
    /// `{"sync": "hub"}`: something came in or waits for him, so the hub and its bell reload.
    /// `{"sync": "layout"}`: a screen was arranged by talk or on another phone, so it reads again.
    func application(_ application: UIApplication,
                     didReceiveRemoteNotification userInfo: [AnyHashable: Any],
                     fetchCompletionHandler completionHandler: @escaping (UIBackgroundFetchResult) -> Void) {
        if userInfo["sync"] as? String == "tasks" {
            NotificationCenter.default.post(name: .sandyTasksChanged, object: nil)
            completionHandler(.newData)
            return
        }
        if userInfo["sync"] as? String == "skills" {
            NotificationCenter.default.post(name: .sandySkillsChanged, object: nil)
            completionHandler(.newData)
            return
        }
        if userInfo["sync"] as? String == "tables" {
            NotificationCenter.default.post(name: .sandyTablesChanged, object: nil)
            completionHandler(.newData)
            return
        }
        if userInfo["sync"] as? String == "hub" {
            NotificationCenter.default.post(name: .sandyHubChanged, object: nil)
            completionHandler(.newData)
            return
        }
        if userInfo["sync"] as? String == "layout" {
            NotificationCenter.default.post(name: .sandyLayoutChanged, object: nil)
            completionHandler(.newData)
            return
        }
        if userInfo["sync"] as? String == "boards" {
            NotificationCenter.default.post(name: .sandyBoardsChanged, object: nil)
            completionHandler(.newData)
            return
        }
        guard userInfo["sync"] as? String == "schedules" else { completionHandler(.noData); return }
        Task { @MainActor in
            await SchedulesStore.reloadReminders(api: NotificationManager.shared.client())
            completionHandler(.newData)
        }
    }

    func application(_ application: UIApplication,
                     didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Logger(subsystem: Bundle.main.bundleIdentifier ?? "SandyApp", category: "push")
            .error("APNs registration failed: \(error.localizedDescription, privacy: .public)")
    }
}

@main
struct SandyApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var state = AppState()
    @StateObject private var lang = LanguageManager.shared

    init() {
        #if DEBUG
        StagedAnswers.begin()
        #endif
        Guidance.configure()
        NavigationLook.set()
    }

    /// The unit tests run inside this app. A session kept on the simulator put the real
    /// screens up meanwhile: they reloaded on the tests' changes and drained the outbox
    /// through the tests' stub network, so a test saw requests it never made.
    private static let underTests = ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil

    var body: some Scene {
        WindowGroup {
            if Self.underTests {
                Color.clear
            } else {
                app
            }
        }
    }

    private var app: some View {
        RootView()
            .environmentObject(state)
            .environmentObject(lang)
            .environment(\.layoutDirection, lang.lang.layoutDirection)
            .environment(\.locale, AppLocale.locale(for: lang.lang))
            .background(WindowDirection(direction: lang.lang.layoutDirection))
            // Her look, with the text and element sizes from Settings › Display.
            .sandyLook()
            .edgeLight()
            // A link in her reply is told from the same one opened by another app or a page.
            .environment(\.openURL, OpenURLAction { url in
                DeepLinkRouter.shared.handle(url, outside: false) ? .handled : .systemAction
            })
            .onOpenURL { url in
                if DeepLinkRouter.shared.handle(url) { return }
                #if canImport(GoogleSignIn)
                GIDSignIn.sharedInstance.handle(url)
                #endif
            }
            .onContinueUserActivity(CSSearchableItemActionType) { activity in
                SpotlightRouter.shared.handle(activity)
            }
    }
}

struct RootView: View {
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var scenePhase
    @State private var handoffDone = false

    var body: some View {
        Group {
            switch state.stage {
            case .launching:   LaunchView()
            case .auth:        AuthView()
            case .consent:     ConsentView()
            case .onboarding:  OnboardingView()
            case .chat:        MainTabView().id(state.dataEpoch)
            case .updateRequired: UpdateRequiredView()
            }
        }
        // Launch-screen mark fades out over the already-rendered app; never blocks touches.
        .overlay {
            if !handoffDone {
                LaunchHandoff { handoffDone = true }
            }
        }
        // On staging every screen says so, and the badge is the way back (`DeveloperView`).
        .overlay(alignment: .top) {
            if state.server == .staging { StagingBadge() }
        }
        .task {
            if state.needsSessionRestore { await state.restoreSession() }
        }
        // زر مركز التحكم بيترك الرابط بالمساحة المشتركة احتياطًا.
        .onChange(of: scenePhase, initial: true) { _, phase in
            // Leaving the front ends an undo offer as kept: its delete goes out now.
            guard phase == .active else { UndoCenter.shared.commitNow(); return }
            DeepLinkRouter.shared.consumeSharedPending()
            // Settings may have changed while away: the permission cards follow.
            Task { await Permissions.shared.refresh() }
            // Changes made offline go out as soon as the app is back in front, the parked
            // ones with them.
            if state.stage == .chat { Task { await Outbox.shared.retryParked(state.api) } }
            // A reminder made away from the phone while it was in the background rings here.
            if state.stage == .chat { Task { await SchedulesStore.reloadReminders(api: state.api) } }
            if state.stage == .chat { Task { await state.refreshFeatures() } }
            // A focus session moved on while away: the lock screen follows.
            if state.stage == .chat { Task { await FocusLiveActivity.shared.refresh(api: state.api) } }
        }
    }
}

/// Continues the system launch screen (Info.plist `UILaunchScreen`) seamlessly, then fades it.
private struct LaunchHandoff: View {
    let onFinished: () -> Void
    @State private var leaving = false

    /// LaunchMark@3x.png is 720 px → 240 pt, the size the launch screen draws it.
    private static let markSize: CGFloat = 240

    var body: some View {
        ZStack {
            Color("LaunchBackground")
                .opacity(leaving ? 0 : 1)
            Image("LaunchMark")
                .resizable()
                .frame(width: Self.markSize, height: Self.markSize)
                .scaleEffect(leaving ? 1.18 : 1)
                .brightness(leaving ? 0.12 : 0)
                .blur(radius: leaving ? 6 : 0)
                .opacity(leaving ? 0 : 1)
        }
        .ignoresSafeArea()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .task {
            withAnimation(Animation.easeOut(duration: 0.42).reduced) { leaving = true }
            try? await Task.sleep(nanoseconds: 450_000_000)
            onFinished()
        }
    }
}

/// تتفادى وميض شاشة الدخول أثناء استعادة الجلسة.
struct LaunchView: View {
    var body: some View {
        ZStack {
            SandyBackground()
            VStack(spacing: Theme.Spacing.lg) {
                SandyFigure(size: 180, mood: "happy")
                LoadingDots()
            }
        }
    }
}
