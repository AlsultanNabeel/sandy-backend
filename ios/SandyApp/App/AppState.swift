import SwiftUI

/// `launching` = نحاول نستعيد الجلسة قبل ما نقرّر دخول/رئيسية.
/// `consent` comes before everything after sign-in: nothing of his reaches the AI services
/// before he agreed (`ConsentView`).
/// `updateRequired`: the server no longer serves this version of the app (`UpdateRequiredView`).
enum Stage { case launching, auth, consent, onboarding, chat, updateRequired }

@MainActor
final class AppState: ObservableObject {

    @Published var stage: Stage = .launching
    @Published var baseURL: String {
        didSet {
            api.baseURL = baseURL
            UserDefaults.standard.set(baseURL, forKey: Backend.urlDefaultsKey)
        }
    }
    @Published var onboarding = OnboardingData()
    /// Moves when «reset my data» worked: the main screen is built again, its stores fresh.
    @Published private(set) var dataEpoch = 0
    /// الإقلاع بيجيب بيانات التعارف أصلًا، فالتبويبات ما لازم تعيد الطلب.
    private var onboardingLoaded = false
    /// What the server says about features for this account: hidden app-wide, and the
    /// switches on for it (`dev_tools` opens the developer screen).
    @Published var serverFeatures = ServerFeatures()
    let api: APIClient
    let subscriptions = SubscriptionManager()

    init() {
        let saved = Backend.currentURL
        baseURL = saved
        api = APIClient(baseURL: saved)
        // 401 → شاشة الدخول. القفزة لـ @MainActor لأن request ممكن يرجع خارج الخيط الرئيسي.
        api.onUnauthorized = { [weak self] in
            Task { @MainActor in
                // A delete still offered for «تراجع» goes into this account's outbox first.
                await UndoCenter.shared.commitBeforeSignOut()
                self?.signOut(keepingUnsent: true)
            }
        }
        api.onConsentNeeded = { [weak self] in
            Task { @MainActor in self?.consentNeededAgain() }
        }
        // A call the server refuses for its sign-in is the same dead session.
        GeminiLiveManager.shared.onSignedOut = { [weak self] in self?.api.onUnauthorized?() }
        // Too old an app for the server, on any request or a call: the update screen.
        api.onUpdateRequired = { [weak self] in
            Task { @MainActor in self?.stage = .updateRequired }
        }
        GeminiLiveManager.shared.onConsentNeeded = { [weak self] in self?.api.onConsentNeeded?() }
        GeminiLiveManager.shared.onUpdateRequired = { [weak self] in self?.api.onUpdateRequired?() }
        // Pick the first screen before the first frame so a known user skips the launch screen.
        if api.token != nil && onboardingDoneCached && consentGivenCached {
            stage = .chat
            launchedFromCache = true
        }
    }

    /// `restoreSession` still has to run once for push setup and the background check.
    private var launchedFromCache = false

    private var verifyTask: Task<Void, Never>?

    var needsSessionRestore: Bool { stage == .launching || launchedFromCache }

    /// توكن غير صالح → نمسحه ونرجّع لشاشة الدخول (fail closed).
    func restoreSession() async {
        launchedFromCache = false
        guard api.token != nil else { stage = .auth; return }

        // Don't block launch on a server round trip; verify in the background instead.
        if onboardingDoneCached && consentGivenCached {
            stage = .chat
            setupPush()
            verifyTask?.cancel()
            verifyTask = Task { [weak self, generation = AccountSession.generation] in
                guard let self else { return }
                await self.verifySessionInBackground(generation: generation)
            }
            return
        }

        do {
            let ob = try await api.getOnboarding()
            onboarding = ob
            onboardingLoaded = true
            route(onboardingDone: ob.done, consentNeeded: ob.consentNeeded)
            setupPush()
        } catch let error as APIError where error.kind == .updateRequired {
            stage = .updateRequired
        } catch let error as APIError where error.kind != .unauthorized {
            // Offline or server restart is not a dead session: keep the token. With no yes
            // known on this phone the consent screen waits; it sends nothing until he agrees.
            stage = consentGivenCached ? .chat : .consent
            setupPush()
        } catch {
            api.token = nil
            stage = .auth
        }
    }

    /// «Try again» on the update screen: the server is asked once more (it may have been
    /// updated to serve this app, or the app was), and the launch goes on from its answer.
    /// The question is the one every launch asks, so a refusal comes back here by itself.
    func recheckUpdate() async {
        do {
            _ = try await api.getFeatures()
        } catch let error as APIError where error.kind == .updateRequired {
            stage = .updateRequired
            return
        } catch {
            // No network or a sign-in to redo: the normal launch below says so.
        }
        stage = .launching
        await restoreSession()
    }

    /// The user may switch accounts while this is in flight; a late 401 or
    /// `done: false` must not hit the new account, hence the generation check.
    private func verifySessionInBackground(generation: Int) async {
        do {
            let ob = try await api.getOnboarding()
            guard generation == AccountSession.generation else { return }
            onboarding = ob
            onboardingLoaded = true
            onboardingDoneCached = ob.done
            consentGivenCached = !ob.consentNeeded
            // A new version of the consent asks again, even of a phone that agreed before.
            if nextStage != .chat { stage = nextStage }
        } catch let error as APIError where error.kind == .unauthorized {
            guard generation == AccountSession.generation else { return }
            signOut(keepingUnsent: true)
        } catch {
            // Offline or a slow server: stay where we are.
        }
    }

    /// Stored per user id so another account on the same phone never inherits them.
    private static let onboardingDoneKey = "sandy_onboarding_done_for"
    private static let consentGivenKey = "sandy_ai_consent_for"

    var onboardingDoneCached: Bool {
        get { cachedForThisUser(Self.onboardingDoneKey) }
        set { cacheForThisUser(Self.onboardingDoneKey, newValue) }
    }

    /// He agreed to what goes to the AI services; the server keeps the yes, this saves a round
    /// trip at launch.
    private var consentGivenCached: Bool {
        get { cachedForThisUser(Self.consentGivenKey) }
        set { cacheForThisUser(Self.consentGivenKey, newValue) }
    }

    private func cachedForThisUser(_ key: String) -> Bool {
        guard let uid = api.currentUserId else { return false }
        return UserDefaults.standard.string(forKey: key) == uid
    }

    private func cacheForThisUser(_ key: String, _ on: Bool) {
        if on, let uid = api.currentUserId {
            UserDefaults.standard.set(uid, forKey: key)
        } else {
            UserDefaults.standard.removeObject(forKey: key)
        }
    }

    /// Consent first, then setup, then the app.
    private var nextStage: Stage {
        !consentGivenCached ? .consent : onboardingDoneCached ? .chat : .onboarding
    }

    private func route(onboardingDone: Bool, consentNeeded: Bool) {
        onboardingDoneCached = onboardingDone
        consentGivenCached = !consentNeeded
        stage = nextStage
    }

    func routeAfterAuth(_ arrival: SignInArrival) {
        AccountSession.next()
        verifyTask?.cancel()
        verifyTask = nil
        route(onboardingDone: arrival.onboardingDone, consentNeeded: arrival.consentNeeded)
        setupPush()
    }

    /// The server says this account has not agreed (yet, or to a new version): back to the
    /// consent screen, whatever was on screen.
    private func consentNeededAgain() {
        onboarding.consentNeeded = true
        consentGivenCached = false
        stage = .consent
    }

    /// His yes on the consent screen: kept on the account first, then the app goes on.
    func giveConsent() async throws {
        try await api.giveConsent()
        onboarding.consentNeeded = false
        consentGivenCached = true
        stage = nextStage
    }

    /// لازم يجي بعد ما يجهز التوكن لأن الطلبات مُصادَقة. آمن للتكرار.
    private func setupPush() {
        NotificationManager.shared.sessionBegan()
        NotificationManager.shared.bindDeviceToken { [weak self] deviceToken in
            guard let self else { return }
            Task {
                guard (try? await self.api.registerPushToken(deviceToken)) != nil else { return }
                NotificationManager.shared.pushTokenRegistered()
            }
        }
        NotificationManager.shared.requestAuthorization()

        let apiRef = api
        Task { await NotificationPrefs.pull(api: apiRef) }

        subscriptions.configure(userId: api.currentUserId)
        Task { await subscriptions.refresh(api: api) }

        serverFeatures = DiskCache.load(ServerFeatures.self, key: Self.featuresKey, userId: api.currentUserId)
            ?? ServerFeatures()
        Task { await refreshFeatures() }
    }

    private static let featuresKey = "features"

    /// What the server turned on for this account: opens on the last answer kept, read again
    /// whenever the app comes back to the front. One that did not come changes nothing, so no
    /// network never takes his tables or pages off the screen.
    func refreshFeatures() async {
        let session = AccountSession.generation
        let userId = api.currentUserId
        guard let got = try? await api.getFeatures(), session == AccountSession.generation else { return }
        if got != serverFeatures { serverFeatures = got }
        DiskCache.save(got, key: Self.featuresKey, userId: userId)
    }

    func refreshOnboarding() async {
        let session = AccountSession.generation
        if let data = try? await api.getOnboarding(), session == AccountSession.generation {
            onboarding = data
            onboardingLoaded = true
            onboardingDoneCached = data.done
            consentGivenCached = !data.consentNeeded
        }
    }

    func refreshOnboardingIfNeeded() async {
        guard !onboardingLoaded else { return }
        await refreshOnboarding()
    }

    func saveProfile(preferredName: String, interests: [String]) async throws {
        try await api.saveOnboarding(preferredName: preferredName, interests: interests)
        onboarding.preferredName = preferredName
        onboarding.interests = interests
    }

    /// Sends a delete still offered for «تراجع» (briefly, never held up by no network) and
    /// what waits in the outbox; true when nothing is left, so a sign-out the user chose
    /// loses nothing (else they are warned first).
    func sendUnsent() async -> Bool {
        await UndoCenter.shared.commitBeforeSignOut()
        await Outbox.shared.retryParked(api)
        return !Outbox.shared.hasUnsent
    }

    /// «Reset my data» worked on the server: the phone forgets the account's data too (the
    /// local part of a sign-out, the unsent changes dropped before the reset), still signed
    /// in, and the screens start over from the server.
    func resetLocalData() {
        clearLocal()
        NotificationManager.shared.sessionBegan()
        let apiRef = api
        Task { await NotificationPrefs.pull(api: apiRef) }
        dataEpoch &+= 1
    }

    var server: Backend.Server { Backend.Server(url: baseURL) }

    /// The developer screen: for an account with `dev_tools` on, and always on staging so
    /// there is a way back.
    var showsDeveloper: Bool { DeveloperAccess.shows(on: serverFeatures.on, server: server) }
    var showsTasks: Bool { ScheduledTasksAccess.shows(on: serverFeatures.on) }
    var showsSkills: Bool { SkillsAccess.shows(on: serverFeatures.on) }
    var showsBrowser: Bool { BrowserAccess.shows(on: serverFeatures.on) }
    var showsConnections: Bool { ConnectionsAccess.shows(on: serverFeatures.on) }
    var showsRules: Bool { RulesAccess.shows(on: serverFeatures.on) }
    var showsSuggestions: Bool { SuggestionsAccess.shows(on: serverFeatures.on) }
    var showsTables: Bool { TablesAccess.shows(on: serverFeatures.on) }
    var showsBoards: Bool { BoardsAccess.shows(on: serverFeatures.on) }
    var showsPeople: Bool { PeopleAccess.shows(on: serverFeatures.on) }
    var showsHub: Bool { HubAccess.shows(on: serverFeatures.on) }
    var showsScenes: Bool { ScenesAccess.shows(on: serverFeatures.on) }
    var showsRadio: Bool { RadioAccess.shows(on: serverFeatures.on) }
    var showsListen: Bool { ListenAccess.shows(on: serverFeatures.on) }
    var showsIdle: Bool { IdleAccess.shows(on: serverFeatures.on) }

    enum SwitchOutcome { case done, unsent }

    /// Moves the app to the other server. Changes not yet sent would go to the wrong one,
    /// so the switch is refused while any wait. The phone then forgets this server's data
    /// (as a sign-out does, the token kept for the way back) and opens the other with its
    /// own sign-in, or the sign-in screen the first time.
    func switchServer(to target: Backend.Server) async -> SwitchOutcome {
        guard target != server else { return .done }
        guard await sendUnsent() else { return .unsent }
        if let session = api.token {
            let apiRef = api
            await NotificationManager.shared.leave(api: apiRef, bearer: session)
        }
        verifyTask?.cancel()
        verifyTask = nil
        clearLocal()
        subscriptions.signOut()
        api.switchServer(to: target)
        baseURL = api.baseURL
        serverFeatures = ServerFeatures()
        onboarding = OnboardingData()
        onboardingLoaded = false
        stage = .launching
        await restoreSession()
        return .done
    }

    /// What sign-out and «reset my data» both clear on the phone. Widgets and scheduled
    /// notifications don't check the session, so they go too.
    private func clearLocal() {
        AccountSession.next()
        DiskCache.clearAll(except: Outbox.fileKey, Outbox.parkedKey, ChatStore.unsentKey)
        SessionReset.clearShared()
        SpotlightIndexer.deleteAll()
        NotificationManager.shared.clearForSignOut()
        WidgetData.clearAll()
    }

    /// نلغي توكن الدفع أولاً (والتوكن لسّا صالح) حتى ما يوصل هالجهاز دفع المستخدم القديم.
    /// `keepingUnsent`: the session ended on its own (a 401), so the outbox stays for this
    /// account's return (on disk, and loaded only for it); a sign-out the user chose (after
    /// the warning) drops it.
    func signOut(keepingUnsent: Bool = false) {
        if let session = api.token {
            let apiRef = api
            Task { await NotificationManager.shared.leave(api: apiRef, bearer: session) }
        }
        verifyTask?.cancel()
        verifyTask = nil

        if !keepingUnsent { Outbox.shared.discard() }
        clearLocal()
        api.token = nil
        subscriptions.signOut()

        onboarding = OnboardingData()
        onboardingLoaded = false
        onboardingDoneCached = false
        consentGivenCached = false
        stage = .auth
    }
}
