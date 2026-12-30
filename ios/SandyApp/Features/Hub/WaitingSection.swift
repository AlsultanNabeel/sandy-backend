import SwiftUI

/// «بانتظارك» on Today: the hub's content where he looks every day. A held question is answered
/// right on its card (a yes that takes something away asks once more); what came in
/// opens in its own shape, its comparison and links as the chat draws them, and opening it is
/// seeing it; a draft or a suggestion is acted on in place. Nothing here when nothing waits.
struct WaitingSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: HubStore
    @State private var opened: OpenedHub?
    @State private var asking: HubAsk?
    @State private var showAll = false
    /// Items with an answer on its way: their buttons rest until it lands.
    @State private var busy: Set<String> = []

    /// Shown before «كمان»: the section stays a glance, the rest one tap away.
    static let glance = 3

    var body: some View {
        Group {
            if !store.isEmpty {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    GroupLabel(title: lang.s("hub.title"), value: AppLocale.number(store.all.count))
                    ForEach(shown, id: \.key) { item in
                        row(item)
                            .transition(.asymmetric(insertion: .opacity,
                                                    removal: .move(edge: .leading).combined(with: .opacity)))
                    }
                    if hidden > 0 {
                        Button(String(format: lang.s("hub.more"), AppLocale.number(hidden))) {
                            withAnimation(Animation.sandy.reduced) { showAll = true }
                        }
                        .buttonStyle(.sandyLink)
                    }
                }
                .animation(Animation.sandy.reduced, value: store.all.map(\.key))
            }
        }
        .smallSheet(item: $opened) { open, close in
            HubResultCard(item: open.item, dismiss: close)
                .onDisappear { withAnimation(Animation.sandy.reduced) { store.drop(open.item) } }
        }
        .smallSheet(item: $asking) { ask, close in
            // A yes that takes something away, a delete: the thing said, then the two answers.
            ConfirmCard(title: lang.s("hub.confirm"), note: ask.item.line.isEmpty ? ask.item.title : ask.item.line,
                        action: lang.s("hub.action." + ask.action), dismiss: close) {
                Task { await act(ask.item, ask.action) }
            }
        }
    }

    private var shown: [HubItem] { showAll ? store.all : Array(store.all.prefix(Self.glance)) }
    private var hidden: Int { store.all.count - shown.count }

    private func row(_ item: HubItem) -> some View {
        let opens = HubItemStyle.opens(item)
        let buttons = item.actions.filter { $0 != "open" && $0 != "seen" }
        return VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SandyRow(icon: HubItemStyle.icon(item), title: item.title, detail: item.parts.shownText(item.line)) {
                if opens {
                    Image(systemName: "chevron.forward")
                        .symbol(Theme.Icon.sm)
                        .foregroundColor(Theme.Colors.quiet)
                        .accessibilityHidden(true)
                }
            }
            if item.expires != nil {
                TimelineView(.periodic(from: .now, by: 30)) { context in
                    if let left = HubStore.timeLeft(item, now: context.date, lang: lang) {
                        QuietNote(left).contentTransition(.numericText())
                    }
                }
            }
            if !buttons.isEmpty {
                HStack(spacing: Theme.Spacing.sm) {
                    ForEach(buttons, id: \.self) { action in
                        Button(lang.s("hub.action." + action)) { tapped(item, action) }
                            .buttonStyle(.sandy(HubItemStyle.isPrimary(action) ? .main : .second))
                    }
                }
                .disabled(busy.contains(item.key))
            }
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
        .contentShape(Rectangle())
        .onTapGesture { if opens { open(item) } }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(opens ? .isButton : [])
        .accessibilityAction { if opens { open(item) } }
    }

    private func tapped(_ item: HubItem, _ action: String) {
        if HubStore.asksFirst(item, action: action) {
            asking = HubAsk(item: item, action: action)
        } else {
            Task { await act(item, action) }
        }
    }

    private func act(_ item: HubItem, _ action: String) async {
        busy.insert(item.key)
        defer { busy.remove(item.key) }
        let before = store.all.count
        let reply = await store.act(item, action: action, api: state.api)
        if store.all.count < before { Haptics.play(.success) }
        if let reply, !reply.isEmpty { NoticeCenter.shared.post(reply) }
        if !store.notice.isEmpty { NoticeCenter.shared.post(store.notice) }
    }

    /// A result opens on its card here; a fill in Sandy's browser; a service on its screen; a question to choose in, in
    /// the chat it was asked in.
    private func open(_ item: HubItem) {
        switch item.kind {
        case "fill":
            DeepLinkRouter.shared.ask(.browserLive(item.id))
        case "connect":
            DeepLinkRouter.shared.ask(.connections)
        case "job", "result", "robot_news":
            Haptics.play(.selection)
            opened = OpenedHub(item: item)
            Task { await store.seen(item, api: state.api) }
        default:
            if let thread = item.thread { ChatPrefill.shared.openConversation(thread) } else {
                DeepLinkRouter.shared.ask(.chat)
            }
        }
    }
}

/// How a hub item looks, and whether its card opens.
enum HubItemStyle {
    static func opens(_ item: HubItem) -> Bool { item.actions.contains("open") }

    static func isPrimary(_ action: String) -> Bool {
        ["yes", "accept", "activate"].contains(action)
    }

    static func icon(_ item: HubItem) -> String {
        switch item.kind {
        case "question": return "questionmark.bubble"
        case "job": return "text.magnifyingglass"
        case "result": return "checklist"
        case "robot_news": return "sparkles"
        case "skill": return "wand.and.stars"
        case "fill": return "safari"
        case "suggestion": return "lightbulb"
        case "connect": return "link"
        default: return "tray"
        }
    }
}

/// A result opened: everything it said, its comparison and links, and where to go on with it.
struct HubResultCard: View {
    @EnvironmentObject var lang: LanguageManager
    let item: HubItem
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(item.title)
            if let at = item.date { QuietNote(TimeWords.text(at)) }
            let words = item.parts.shownText(item.line)
            if !words.isEmpty {
                Text(verbatim: words)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !item.parts.isEmpty {
                ChatPartsView(parts: item.parts, text: words, framed: false, enabled: false) { _ in }
            }
            if item.kind == "job", let thread = item.thread {
                way(on: "hub.inChat") { ChatPrefill.shared.openConversation(thread) }
            } else if item.kind == "result" {
                way(on: "hub.openTask") { DeepLinkRouter.shared.ask(.scheduledTasks) }
            }
        }
    }

    private func way(on title: String, _ go: @escaping () -> Void) -> some View {
        SandyButton(title: lang.s(title)) {
            dismiss()
            go()
        }
    }
}

/// A result open on its card.
struct OpenedHub: Identifiable {
    let item: HubItem
    var id: String { item.key }
}

/// An action waiting on his second yes.
struct HubAsk: Identifiable {
    let item: HubItem
    let action: String
    var id: String { item.key + ":" + action }
}

/// A change made anywhere else shows at once: after a chat turn or a call, on the server's
/// `{"sync": "hub"}` push, back in the front, and every `HubFollow.every` while Today is on screen
/// (pushes wait on the paid account).
struct HubFollow: ViewModifier {
    static let every: Duration = .seconds(20)
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: HubStore
    /// False where nothing of the hub is shown: no reads for it.
    var on = true
    @State private var onScreen = false

    func body(content: Content) -> some View {
        content
            .onAppear { onScreen = true }
            .onDisappear { onScreen = false }
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                if on { Task { await store.refresh(api: state.api) } }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyHubChanged)) { _ in
                if on { Task { await store.refresh(api: state.api) } }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyJobEnded)) { _ in
                if on { Task { await store.refresh(api: state.api) } }
            }
            .onChange(of: phase) { _, now in
                if on, now == .active { Task { await store.refresh(api: state.api) } }
            }
            .task(id: onScreen) {
                guard on, onScreen else { return }
                await store.refresh(api: state.api)
                while !Task.isCancelled {
                    try? await Task.sleep(for: Self.every)
                    if Task.isCancelled { break }
                    if phase == .active { await store.refresh(api: state.api) }
                }
            }
    }
}
