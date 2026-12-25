import SwiftUI

/// «بانتظارك» on Today: the hub's content where he looks every day. A held question is answered
/// right on its card (a yes that takes something away asks once more, in a bubble); what came in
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
                    header
                    ForEach(shown, id: \.key) { item in
                        row(item)
                            .transition(.asymmetric(insertion: .opacity,
                                                    removal: .move(edge: .leading).combined(with: .opacity)))
                    }
                    if hidden > 0 {
                        Button {
                            withAnimation(Animation.spring(response: 0.4,
                                                           dampingFraction: 0.85).reduced) { showAll = true }
                        } label: {
                            Text(String(format: lang.s("hub.more"), AppLocale.number(hidden)))
                                .font(Theme.Typography.callout)
                                .foregroundColor(Theme.Colors.accent)
                                .frame(minHeight: 44)
                        }
                        .buttonStyle(PressScale())
                    }
                }
                .animation(Animation.spring(response: 0.4, dampingFraction: 0.85).reduced, value: store.all.map(\.key))
            }
        }
        .bubble(item: $opened) { open, close in
            HubResultCard(item: open.item, dismiss: close)
                .onDisappear {
                    withAnimation(Animation.spring(response: 0.4,
                                                   dampingFraction: 0.85).reduced) { store.drop(open.item) }
                }
        }
        .bubble(item: $asking) { ask, close in
            HubConfirmCard(item: ask.item, action: ask.action, dismiss: close) {
                Task { await act(ask.item, ask.action) }
            }
        }
    }

    private var shown: [HubItem] { showAll ? store.all : Array(store.all.prefix(Self.glance)) }
    private var hidden: Int { store.all.count - shown.count }

    private var header: some View {
        HStack {
            Text(lang.s("hub.title"))
            Spacer()
            Text(AppLocale.number(store.all.count)).contentTransition(.numericText())
        }
        .scaledFont(13, weight: .semibold, design: .rounded)
        .foregroundColor(Theme.Colors.tertiaryText)
        .textCase(.uppercase)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private func row(_ item: HubItem) -> some View {
        let opens = HubItemStyle.opens(item)
        return VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(alignment: .top, spacing: Theme.Spacing.md) {
                KindIcon(symbol: HubItemStyle.icon(item), color: HubItemStyle.color(item), size: 34)
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: item.title)
                        .font(Theme.Typography.body.weight(.semibold))
                        .foregroundColor(Theme.Colors.primaryText)
                        .fixedSize(horizontal: false, vertical: true)
                    if !item.parts.shownText(item.line).isEmpty {
                        Text(verbatim: item.parts.shownText(item.line))
                            .font(Theme.Typography.subheadline)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .lineLimit(2)
                    }
                    if item.expires != nil {
                        TimelineView(.periodic(from: .now, by: 30)) { context in
                            if let left = HubStore.timeLeft(item, now: context.date, lang: lang) {
                                Text(left)
                                    .font(Theme.Typography.caption)
                                    .foregroundColor(Theme.Colors.tertiaryText)
                                    .contentTransition(.numericText())
                            }
                        }
                    }
                }
                Spacer(minLength: 0)
                if opens {
                    Image(systemName: "chevron.forward")
                        .font(.caption.weight(.semibold))
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .flipsForRightToLeftLayoutDirection(true)
                        .padding(.top, 10)
                        .accessibilityHidden(true)
                }
            }
            let buttons = item.actions.filter { $0 != "open" && $0 != "seen" }
            if !buttons.isEmpty {
                HStack(spacing: Theme.Spacing.sm) {
                    ForEach(buttons, id: \.self) { action in
                        HubActionButton(title: lang.s("hub.action." + action),
                                        primary: HubItemStyle.isPrimary(action),
                                        busy: busy.contains(item.key)) {
                            tapped(item, action)
                        }
                    }
                }
                .padding(.leading, 34 + Theme.Spacing.md)
            }
        }
        .padding(Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Colors.card))
        .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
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

/// How a hub item looks: its shape and colour, and whether its card opens.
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

    static func color(_ item: HubItem) -> Color {
        switch item.kind {
        case "question", "suggestion", "connect", "robot_news": return Theme.Colors.accent
        case "job", "result": return Theme.Kinds.doing
        default: return Theme.Kinds.quiet
        }
    }
}

/// A button on a hub card: the answer he is likely to give filled, the other outlined.
struct HubActionButton: View {
    let title: String
    let primary: Bool
    var busy = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(verbatim: title)
                .font(Theme.Typography.button)
                .foregroundColor(primary ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                .padding(.horizontal, Theme.Spacing.md)
                .frame(minWidth: 64, minHeight: 44)
                .background(Capsule().fill(primary ? Theme.Colors.accent : Theme.Colors.surface))
        }
        .buttonStyle(PressScale())
        .disabled(busy)
        .opacity(busy ? 0.5 : 1)
    }
}

/// A result opened: everything it said, its comparison and links, and where to go on with it.
struct HubResultCard: View {
    @EnvironmentObject var lang: LanguageManager
    let item: HubItem
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(spacing: Theme.Spacing.sm) {
                KindIcon(symbol: HubItemStyle.icon(item), color: HubItemStyle.color(item), size: 30)
                if let at = item.date {
                    Text(TimeWords.text(at))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
                Spacer(minLength: 0)
            }
            Text(verbatim: item.title)
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            let words = item.parts.shownText(item.line)
            if !words.isEmpty {
                Text(verbatim: words)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !item.parts.isEmpty {
                ChatPartsView(parts: item.parts, text: words, framed: false, enabled: false) { _ in }
            }
            HStack(spacing: Theme.Spacing.sm) {
                if item.kind == "job", let thread = item.thread {
                    HubActionButton(title: lang.s("hub.inChat"), primary: true) {
                        dismiss()
                        ChatPrefill.shared.openConversation(thread)
                    }
                } else if item.kind == "result" {
                    HubActionButton(title: lang.s("hub.openTask"), primary: true) {
                        dismiss()
                        DeepLinkRouter.shared.ask(.scheduledTasks)
                    }
                }
                HubActionButton(title: lang.s("common.done"), primary: false, action: dismiss)
            }
        }
    }
}

/// «متأكد؟» for a yes that takes something away, a delete: the thing said, then the two answers.
struct HubConfirmCard: View {
    @EnvironmentObject var lang: LanguageManager
    let item: HubItem
    let action: String
    let dismiss: () -> Void
    let confirm: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(lang.s("hub.confirm"))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
            Text(verbatim: item.line.isEmpty ? item.title : item.line)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: Theme.Spacing.sm) {
                Button {
                    dismiss()
                    confirm()
                } label: {
                    Text(lang.s("hub.action." + action))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.onFill)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.danger))
                }
                .buttonStyle(PressScale())
                Button(action: dismiss) {
                    Text(lang.s("common.cancel"))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.primaryText)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.surface))
                }
                .buttonStyle(PressScale())
            }
        }
    }
}

/// A result open in its bubble.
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
