import StoreKit
import SwiftUI

/// The four places of the app, always at the bottom of the screen and always named. His account is
/// not one of them: its button is in the corner of all four (`AccountButton`).
enum MainTab: Int, Hashable, CaseIterable {
    case today, sandy, home, life
}

/// The system's own tab bar over the four stacks. A tab keeps its place while he is in another; a
/// tap on the one he is in takes it back to its root.
struct MainTabView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var selection: MainTab = .today
    /// Tabs with a screen pushed over their root.
    @State private var deep: Set<MainTab> = []
    /// Bumped to rebuild a tab's stack at its root: its pushes are `NavigationLink`s with
    /// destinations, which no path binding can pop.
    @State private var resets: [MainTab: Int] = [:]

    /// The conversation, kept while a tab's stack is rebuilt.
    @StateObject private var chat = ChatStore()

    @ObservedObject private var notifs = NotificationManager.shared

    @ObservedObject private var router = DeepLinkRouter.shared
    @ObservedObject private var spotlight = SpotlightRouter.shared
    @ObservedObject private var callScreen = CallScreen.shared
    /// Where the call's screen finds the button it grows out of.
    @Namespace private var callSpace
    @State private var browserSheet: BrowserSheet?
    @State private var boardSheet: BoardSheet?
    @ObservedObject private var call = GeminiLiveManager.shared
    @ObservedObject private var radio = RadioPlayer.shared
    @ObservedObject private var review = ReviewPrompter.shared
    @Environment(\.requestReview) private var requestReview

    var body: some View {
        TabView(selection: Binding(get: { selection }, set: tapped)) {
            Tab(value: MainTab.today) { stack(.today) { TodayView() } } label: { label("tabs.today", "sun.max") }
            Tab(value: MainTab.sandy) { stack(.sandy) { ChatView(store: chat) } } label: {
                Label { Text(lang.s("tabs.sandy")) } icon: { SandyTabMark.image(on: selection == .sandy) }
            }
            Tab(value: MainTab.home) { stack(.home) { ControlView() } } label: { label("tabs.home", "house") }
            Tab(value: MainTab.life) { stack(.life) { LifeView() } } label: { label("tabs.life", "heart") }
        }
        .environment(\.callSpace, callSpace)
        // Above the tab bar.
        .undoOverlay(bottom: 60)
        .noticeOverlay()
        .background(SandyBackground())
        // The light round the screen follows the call, its screen open or not.
        .onChange(of: LightMood.ofCall(call.phase, working: call.working, muted: call.muted),
                  initial: true) { _, mood in
            SandyLight.shared.loudness = { call.loudness }
            SandyLight.shared.show(mood, from: .call)
        }
        .task {
            RadioPlayer.shared.attach(server: state.api)
            await state.refreshOnboardingIfNeeded()
        }
        // His pages (`LayoutStore`): read once here for every tab, and again when Sandy or
        // another phone changed them (`{"sync": "layout"}`).
        .task { await LayoutStore.shared.load(api: state.api) }
        .refreshOnReturn { await LayoutStore.shared.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyLayoutChanged)) { _ in
            Task { await LayoutStore.shared.load(api: state.api) }
        }
        .animation(Animation.sandy.reduced, value: call.inCall)
        .animation(Animation.sandy.reduced, value: radio.isPlaying)
        // A good moment came (tasks finished, a week of conversations): ask, a beat later.
        .onChange(of: review.askNow) { _, ask in
            guard ask else { return }
            review.askNow = false
            Task {
                try? await Task.sleep(for: .seconds(1.5))
                requestReview()
            }
        }
        // «إنهاء» من الـ Live Activity / الجزيرة الديناميكية (sandy://call/end), screen open or not.
        .onReceive(DeepLinkRouter.shared.endCall) { _ in
            call.stop()
            callScreen.isOpen = false
        }
        .sheet(item: $notifs.pendingRoute) { route in
            NavigationStack { routeView(route) }
                .background(SandyBackground())
                .environmentObject(state)
                .environmentObject(lang)
                .environment(\.layoutDirection, lang.lang.layoutDirection)
                .environment(\.locale, AppLocale.locale(for: lang.lang))
        }
        // التنبيه اليومي مش ورقة: بطاقته عالرئيسية، فنبدّل للرئيسية ونصفّر المسار.
        .onChange(of: notifs.pendingRoute) { _, route in
            if route == .dailyNudge {
                show(.today)
                notifs.pendingRoute = nil
            }
        }
        // `initial` يلتقط رابطًا وصل قبل ما تنبني هالشاشة.
        .onChange(of: router.pending, initial: true) { _, waiting in
            guard waiting != nil, let link = router.take() else { return }
            open(link)
        }
        .onChange(of: spotlight.pendingTab, initial: true) { _, tab in
            guard let tab else { return }
            spotlight.pendingTab = nil
            show(tab)
        }
        .sheet(item: $browserSheet) { sheet in
            Group {
                switch sheet {
                case .login(let page): BrowserLoginView(url: page)
                case .live(let job): NavigationStack { LiveBrowserView(jobId: job) }
                case .site(let site): NavigationStack { BrowserView(focus: site) }
                }
            }
            .environmentObject(state)
            .environmentObject(lang)
            .environment(\.layoutDirection, lang.lang.layoutDirection)
            .environment(\.locale, AppLocale.locale(for: lang.lang))
        }
        .sheet(item: $boardSheet) { sheet in
            NavigationStack { BoardView(boardID: sheet.id) }
                .environmentObject(state)
                .environmentObject(lang)
                .environment(\.layoutDirection, lang.lang.layoutDirection)
                .environment(\.locale, AppLocale.locale(for: lang.lang))
        }
        .fullScreenCover(isPresented: $callScreen.isOpen) {
            LiveVoiceView()
                .navigationTransition(.zoom(sourceID: callScreen.from, in: callSpace))
                .environmentObject(state)
                .environmentObject(lang)
                .environment(\.layoutDirection, lang.lang.layoutDirection)
                .environment(\.locale, AppLocale.locale(for: lang.lang))
        }
    }

    /// A tab's name and its symbol, in outline whether it is the one shown or not.
    private func label(_ title: String, _ icon: String) -> some View {
        Label(lang.s(title), systemImage: icon).environment(\.symbolVariants, .none)
    }

    /// One tab's stack, what is playing (a call, the radio) between it and the tabs. Its root
    /// leaving the screen while its tab is the one shown means a screen was pushed over it; a tab
    /// switch hides it with the selection already moved.
    private func stack<Root: View>(_ tab: MainTab, @ViewBuilder root: () -> Root) -> some View {
        NavigationStack {
            root()
                .onAppear { deep.remove(tab) }
                .onDisappear { if selection == tab { deep.insert(tab) } }
        }
        .id(resets[tab, default: 0])
        .safeAreaInset(edge: .bottom, spacing: 0) { playing(tab) }
    }

    @ViewBuilder
    private func playing(_ tab: MainTab) -> some View {
        let inCall = call.inCall && !callScreen.isOpen
        let onAir = state.showsRadio && radio.isPlaying
        VStack(spacing: 6) {
            if inCall { CallBar(live: call, place: "bar.\(tab)") }
            if onAir { RadioBar(radio: radio) }
        }
        .padding(.vertical, inCall || onAir ? 6 : 0)
        .animation(Animation.sandy.reduced, value: inCall)
        .animation(Animation.sandy.reduced, value: onAir)
    }

    /// A tap on a tab: the one he is in goes back to its root.
    private func tapped(_ tab: MainTab) {
        if tab == selection { show(tab) } else { selection = tab }
    }

    /// Shows a tab at its root.
    private func show(_ tab: MainTab) {
        if deep.remove(tab) != nil { resets[tab, default: 0] += 1 }
        selection = tab
    }

    private func open(_ link: DeepLink) {
        switch link {
        case .chat:
            show(.sandy)
        case .home:
            show(.home)
        case .call:
            callScreen.open()
        case .quickAdd:
            // Adding anything is the ask bar on Today.
            show(.today)
            AskFocus.shared.wanted = true
        case .reminders, .tasksList, .scheduledTasks, .suggestions, .connections:
            openScreen(link)
        case .hub:
            // What waits for him is «بانتظارك» on Today.
            show(.today)
        case .browserLogin, .browserLive, .browserSite:
            openBrowser(link)
        case .board(let id):
            if state.showsBoards { boardSheet = BoardSheet(id: id) }
        }
    }

    /// A screen of its own: only for an account the server shows it to.
    private func openScreen(_ link: DeepLink) {
        switch link {
        case .reminders: notifs.pendingRoute = .reminders
        case .tasksList: notifs.pendingRoute = .tasks
        case .scheduledTasks where state.showsTasks: notifs.pendingRoute = .scheduledTasks
        case .suggestions where state.showsSuggestions: notifs.pendingRoute = .suggestions
        case .connections where state.showsConnections: notifs.pendingRoute = .connections
        default: break
        }
    }

    /// A browser link: only for an account the server shows the browser to.
    private func openBrowser(_ link: DeepLink) {
        guard state.showsBrowser else { return }
        switch link {
        case .browserLogin(let page, let outside):
            guard outside else { browserSheet = .login(page); return }
            Task {
                // From outside, a sign-in page opens only for a site he added; else it is his to add.
                let site = BrowserSite.name(of: page.absoluteString)
                let mine = (try? await state.api.browserSites()) ?? []
                browserSheet = mine.contains { $0.site == site } ? .login(page) : .site(site)
            }
        case .browserLive(let job):
            browserSheet = .live(job)
        case .browserSite(let site):
            browserSheet = .site(site)
        default:
            break
        }
    }

    @ViewBuilder
    private func routeView(_ route: NotifRoute) -> some View {
        switch route {
        case .reminders:  SchedulesView()
        case .tasks:      ItemsView(kind: KindsStore.shared.kindOrBare("tasks", .list))
        case .future:     SchedulesView(kind: "message_to_future_self")
        case .insights:   LogView()
        case .dailyNudge: EmptyView()
        case .scheduledTasks: ScheduledTasksView()
        case .suggestions: SuggestionsView()
        case .connections: ConnectionsView()
        }
    }
}

/// Her mark as the picture of her tab: in her own colours, quieter while he is in another.
@MainActor
enum SandyTabMark {
    static func image(on: Bool) -> Image { Image(uiImage: on ? shown : resting) }

    private static let shown = draw(1)
    private static let resting = draw(0.6)

    private static func draw(_ strength: Double) -> UIImage {
        let renderer = ImageRenderer(content: SandyMark(width: 38).opacity(strength))
        renderer.scale = 3
        return (renderer.uiImage ?? UIImage()).withRenderingMode(.alwaysOriginal)
    }
}

/// The way to his account, in the same corner of all four tabs.
struct AccountButton: ToolbarContent {
    var body: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            NavigationLink { ProfileView() } label: { Image(systemName: "person").cornerButton() }
                .accessibilityLabel(LanguageManager.shared.s("today.profile"))
        }
    }
}

/// A page opened from a link (`sandy://boards/<id>`).
struct BoardSheet: Identifiable {
    let id: String
}

/// A browser screen a link in Sandy's reply opens over the tabs.
enum BrowserSheet: Identifiable {
    case login(URL)
    case live(String)
    case site(String)

    var id: String {
        switch self {
        case .login(let url): return "login:" + url.absoluteString
        case .live(let job): return "live:" + job
        case .site(let site): return "site:" + site
        }
    }
}
