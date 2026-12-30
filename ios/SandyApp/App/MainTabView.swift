import StoreKit
import SwiftUI
import TipKit

/// الترتيب ثابت ومرتبط بـ `selection` حتى نقدر نبدّل التبويب برمجيًّا.
/// الحساب (ProfileView) مش تبويب — نوصله من زر الأفاتار بالرئيسية.
enum MainTab: Int, Hashable, CaseIterable {
    case today, sandy, life
}

/// Today and My Life with Sandy between them. The system's tab bar is hidden for her own
/// (`SandyTabBar`); the chat has none, only a way back to where he came from.
struct MainTabView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var selection: MainTab = .today
    /// Where the chat's way back leads.
    @State private var beforeChat: MainTab = .today
    /// Tabs with a screen pushed over their root. Tapping such a tab's button takes it
    /// back to its root, as «back» all the way would.
    @State private var deep: Set<MainTab> = []
    /// Bumped to rebuild a tab's stack at its root: its pushes are `NavigationLink`s with
    /// destinations, which no path binding can pop.
    @State private var resets: [MainTab: Int] = [:]

    @ObservedObject private var notifs = NotificationManager.shared

    @ObservedObject private var router = DeepLinkRouter.shared
    @ObservedObject private var spotlight = SpotlightRouter.shared
    @State private var showLiveCall = false
    @State private var browserSheet: BrowserSheet?
    @State private var boardSheet: BoardSheet?
    @ObservedObject private var call = GeminiLiveManager.shared
    @ObservedObject private var radio = RadioPlayer.shared
    @ObservedObject private var review = ReviewPrompter.shared
    @Environment(\.requestReview) private var requestReview

    /// لما يطلع الكيبورد نخفي شريط التبويبات حتى ما يزاحمه.
    @State private var keyboardUp = false

    var body: some View {
        VStack(spacing: 0) {
            TabView(selection: $selection) {
                stack(.today) { TodayView() }
                stack(.sandy) { ChatView { select(beforeChat) } }
                stack(.life) { LifeView() }
            }
            // Above the tab bar and clear of a list's add field.
            .undoOverlay(bottom: 72)
            .noticeOverlay()

            if call.inCall && !showLiveCall {
                CallBar(live: call) { showLiveCall = true }
                    .padding(.bottom, 6)
            }
            if state.showsRadio && radio.isPlaying {
                RadioBar(radio: radio)
                    .padding(.bottom, 6)
            }
            if !keyboardUp && selection != .sandy {
                SandyTabBar(selection: selection, select: select)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .background(SandyBackground())
        .onChange(of: selection) { old, now in if now == .sandy { beforeChat = old } }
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
            showLiveCall = false
        }
        .onReceive(NotificationCenter.default.publisher(
            for: UIResponder.keyboardWillShowNotification)) { _ in
            withAnimation(Animation.sandy.reduced) { keyboardUp = true }
        }
        .onReceive(NotificationCenter.default.publisher(
            for: UIResponder.keyboardWillHideNotification)) { _ in
            withAnimation(Animation.sandy.reduced) { keyboardUp = false }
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
                selection = .today
                RestOfDay.shared.open()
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
            selection = tab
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
        .sheet(isPresented: $showLiveCall) {
            LiveVoiceView()
                .environmentObject(state)
                .environmentObject(lang)
                .environment(\.layoutDirection, lang.lang.layoutDirection)
                .environment(\.locale, AppLocale.locale(for: lang.lang))
        }
    }

    /// One tab's stack. Its root leaving the screen while its tab is the one shown means
    /// a screen was pushed over it; a tab switch hides it with the selection already moved.
    private func stack<Root: View>(_ tab: MainTab, @ViewBuilder root: () -> Root) -> some View {
        NavigationStack {
            root()
                .onAppear { deep.remove(tab) }
                .onDisappear { if selection == tab { deep.insert(tab) } }
        }
        .id(resets[tab, default: 0])
        .toolbar(.hidden, for: .tabBar)
        .tag(tab)
    }

    /// A tab bar button: shows the tab, at its root.
    private func select(_ tab: MainTab) {
        if tab == .today { RestOfDay.shared.isOpen = false }
        if deep.remove(tab) != nil { resets[tab, default: 0] += 1 }
        withAnimation(Animation.sandy.reduced) { selection = tab }
    }

    private func open(_ link: DeepLink) {
        switch link {
        case .chat:
            withAnimation(Animation.sandy.reduced) { selection = .sandy }
        case .call:
            showLiveCall = true
        case .quickAdd:
            // Adding anything is the ask bar on Today now.
            selection = .today
            RestOfDay.shared.open(writing: true)
        case .reminders, .tasksList, .scheduledTasks, .suggestions, .connections:
            openScreen(link)
        case .hub:
            // What waits for him is «بانتظارك» on Today.
            selection = .today
            RestOfDay.shared.open()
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

// MARK: - The bottom bar

/// The curve of her head rising from the bottom, her mark on top of it: a tap talks to her in the
/// chat, a long press calls her. Today on one side, My Life on the other.
struct SandyTabBar: View {
    let selection: MainTab
    /// Shows a tab at its root.
    let select: (MainTab) -> Void
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        ZStack(alignment: .top) {
            HeadCurve()
                .fill(LinearGradient(colors: [Theme.Colors.surface2, Theme.Colors.surface1, Theme.Colors.home],
                                     startPoint: .top, endPoint: .bottom))
                .overlay(HeadCurve().stroke(Theme.Colors.rim.opacity(0.34), lineWidth: 1))
                .padding(.top, 28)
                .ignoresSafeArea(edges: .bottom)
            HStack(alignment: .top, spacing: 0) {
                side(.today, icon: "sun.max", title: "tabs.today")
                TalkButton(onTap: { select(.sandy) }, onHold: { DeepLinkRouter.shared.ask(.call) })
                side(.life, icon: "heart", title: "tabs.life")
            }
        }
        .frame(height: 102)
        // The bar keeps its shape at the largest sizes, like the system's.
        .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    private func side(_ tab: MainTab, icon: String, title: String) -> some View {
        let selected = selection == tab
        return Button { select(tab) } label: {
            VStack(spacing: Theme.Spacing.xs) {
                Image(systemName: icon).symbol(22, weight: selected ? .semibold : .regular)
                Text(lang.s(title)).font(selected ? Theme.Typography.label : Theme.Typography.quiet)
            }
            .foregroundColor(selected ? Theme.Colors.eye : Theme.Colors.quiet)
            .frame(maxWidth: .infinity, minHeight: 50)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.top, 50)
        .accessibilityLabel(lang.s(title))
        .accessibilityAddTraits(selected ? [.isButton, .isSelected] : .isButton)
    }
}

/// The top of a wide oval, as wide as her head would be if the screen were her face.
private struct HeadCurve: Shape {
    func path(in rect: CGRect) -> Path {
        let width = rect.width * 1.7
        return Path(ellipseIn: CGRect(x: rect.midX - width / 2, y: rect.minY, width: width, height: width * 0.46))
    }
}

/// Her mark on the bar.
private struct TalkButton: View {
    @EnvironmentObject var lang: LanguageManager
    let onTap: () -> Void
    let onHold: () -> Void

    var body: some View {
        VStack(spacing: Theme.Spacing.xs) {
            SandyMark(width: 98)
            Text(lang.s("tabs.talk"))
                .font(Theme.Typography.label)
                .foregroundColor(Theme.Colors.eye)
        }
        .frame(width: 124)
        .contentShape(Rectangle())
        .onTapGesture { onTap() }
        .onLongPressGesture(minimumDuration: 0.35) {
            Haptics.play(.listening)
            // Found it: the hint never shows again.
            HoldToCallTip().invalidate(reason: .actionPerformed)
            onHold()
        }
        .popoverTip(HoldToCallTip(), arrowEdge: .bottom)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("tabs.sandy"))
        .accessibilityHint(lang.s("today.holdToTalk"))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { onTap() }
        .accessibilityAction(named: lang.s("chat.liveCall")) { onHold() }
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
