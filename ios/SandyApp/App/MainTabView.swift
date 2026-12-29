import StoreKit
import SwiftUI
import TipKit

/// الترتيب ثابت ومرتبط بـ `selection` حتى نقدر نبدّل التبويب برمجيًّا.
/// الحساب (ProfileView) مش تبويب — نوصله من زر الأفاتار بالرئيسية.
enum MainTab: Int, Hashable, CaseIterable {
    case today, sandy, life

    var icon: String {
        switch self {
        case .today: return "sun.max.fill"
        case .sandy: return "sparkles"
        case .life:  return "heart.text.square.fill"
        }
    }

    var titleKey: String {
        switch self {
        case .today: return "tabs.today"
        case .sandy: return "tabs.sandy"
        case .life:  return "tabs.life"
        }
    }
}

/// شريط آبل مخفي ومستبدل بشريط ساندي الزجاجي الطافي.
struct MainTabView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var selection: MainTab = .today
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
                stack(.sandy) { ChatView() }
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
            if !keyboardUp {
                FloatingTabBar(selection: selection, select: select)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .background(SandyBackground())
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
        .animation(Animation.spring(response: 0.4, dampingFraction: 0.85).reduced, value: call.inCall)
        .animation(Animation.spring(response: 0.4, dampingFraction: 0.85).reduced, value: radio.isPlaying)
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
            withAnimation(Animation.spring(response: 0.35, dampingFraction: 0.9).reduced) { keyboardUp = true }
        }
        .onReceive(NotificationCenter.default.publisher(
            for: UIResponder.keyboardWillHideNotification)) { _ in
            withAnimation(Animation.spring(response: 0.35, dampingFraction: 0.9).reduced) { keyboardUp = false }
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
        if deep.remove(tab) != nil { resets[tab, default: 0] += 1 }
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.78).reduced) { selection = tab }
    }

    private func open(_ link: DeepLink) {
        switch link {
        case .chat:
            withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.85).reduced) { selection = .sandy }
        case .call:
            showLiveCall = true
        case .quickAdd:
            // Adding anything is the ask bar on Today now.
            selection = .today
            AskBarFocus.shared.request &+= 1
        case .reminders, .tasksList, .scheduledTasks, .suggestions, .connections:
            openScreen(link)
        case .hub:
            // What waits for him is «بانتظارك» on Today.
            withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.85).reduced) { selection = .today }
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

// MARK: - FloatingTabBar
struct FloatingTabBar: View {
    let selection: MainTab
    /// Shows a tab at its root.
    let select: (MainTab) -> Void
    @EnvironmentObject var lang: LanguageManager

    /// Today and My Life on the sides; Sandy is the orb in the middle. Tap talks to her in
    /// chat, a long press calls her.
    var body: some View {
        HStack(spacing: 0) {
            sideButton(.today)
            SandyOrb(selected: selection == .sandy) {
                select(.sandy)
            } onHold: {
                DeepLinkRouter.shared.ask(.call)
            }
            .offset(y: -14)
            sideButton(.life)
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, 6)
        .cardSurface(cornerRadius: Theme.Radius.pill)
        .shadow(color: Theme.Shadow.liftColor,
                radius: Theme.Shadow.liftRadius, x: 0, y: Theme.Shadow.liftY)
        .padding(.horizontal, Theme.Spacing.xl)
        .padding(.bottom, Theme.Spacing.sm)
        // The bar keeps its shape at the largest sizes, like the system's.
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    private func sideButton(_ tab: MainTab) -> some View {
        let selected = selection == tab
        return Button {
            select(tab)
        } label: {
            VStack(spacing: 3) {
                Image(systemName: tab.icon).scaledFont(19, weight: .semibold)
                Text(lang.s(tab.titleKey)).scaledFont(11, weight: .semibold, design: .rounded)
            }
            .foregroundColor(selected ? Theme.Colors.accent : Theme.Colors.secondaryText)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(lang.s(tab.titleKey))
        .accessibilityAddTraits(selected ? [.isButton, .isSelected] : .isButton)
    }
}

/// Sandy in the tab bar: her face in a ring. It lights up and breathes only while she is
/// listening (a call is on), so the light means something.
private struct SandyOrb: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var live = GeminiLiveManager.shared
    let selected: Bool
    let onTap: () -> Void
    let onHold: () -> Void
    @State private var breathe = false

    var body: some View {
        let listening = live.inCall
        ZStack {
            if listening {
                Circle()
                    .fill(Theme.Colors.accent.opacity(0.22))
                    .frame(width: breathe ? 76 : 64, height: breathe ? 76 : 64)
                    .blur(radius: 6)
            }
            Circle()
                .fill(Theme.Colors.surface)
                .frame(width: 58, height: 58)
                .overlay(Circle().strokeBorder(
                    selected || listening ? Theme.Colors.accent : Theme.Colors.accent.opacity(0.45),
                    lineWidth: selected ? 3 : 2))
                .sandyGlow(listening)
            SandyAvatar(size: 46, mood: listening ? "listening" : "idle")
        }
        .frame(width: 80)
        .contentShape(Circle())
        .onTapGesture { onTap() }
        .onLongPressGesture(minimumDuration: 0.35) {
            Haptics.play(.listening)
            // Found it: the hint never shows again.
            OrbCallTip().invalidate(reason: .actionPerformed)
            onHold()
        }
        .popoverTip(OrbCallTip(), arrowEdge: .bottom)
        .onAppear {
            withAnimation(Animation.easeInOut(duration: 2.4).repeatForever(autoreverses: true).reduced) {
                breathe = true
            }
        }
        .accessibilityLabel(lang.s("tabs.sandy"))
        .accessibilityHint(lang.s("today.holdToTalk"))
        .accessibilityAddTraits(.isButton)
    }
}

/// A browser screen a link in Sandy's reply opens over the tabs.
/// A page opened from a link (`sandy://boards/<id>`).
struct BoardSheet: Identifiable {
    let id: String
}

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
