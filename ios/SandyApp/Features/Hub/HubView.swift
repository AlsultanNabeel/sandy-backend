import SwiftUI

/// The hub: one place for what came in, what is drafted, and what waits for his answer. A held
/// question shows the time it has left; a yes that takes something away asks once more with the
/// system's dialog first. Opened from the bell on Today, and from `sandy://hub`.
struct HubView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: HubStore
    @Environment(\.dismiss) private var dismiss
    @State private var asking: HubAsk?

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if store.isEmpty && !store.loading {
                HubEmpty()
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
            section("hub.waiting", store.page.waiting)
            section("hub.results", store.page.results)
            section("hub.drafts", store.page.drafts)
        }
        .overlay { if store.loading && store.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("hub.title"))
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog(lang.s("hub.confirm"), isPresented: Binding(
            get: { asking != nil }, set: { if !$0 { asking = nil } }), titleVisibility: .visible,
            presenting: asking) { ask in
            Button(lang.s("hub.action." + ask.action), role: .destructive) {
                Task { await act(ask.item, ask.action) }
            }
        } message: { ask in
            Text(ask.item.line.isEmpty ? ask.item.title : ask.item.line)
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .modifier(HubFollow(store: store))
    }

    @ViewBuilder
    private func section(_ key: String, _ items: [HubItem]) -> some View {
        if !items.isEmpty {
            Section(lang.s(key)) {
                ForEach(items, id: \.self) { row($0) }
            }
        }
    }

    private func row(_ item: HubItem) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(item.title)
                .font(Theme.Typography.body.weight(.semibold))
                .foregroundColor(Theme.Colors.primaryText)
            if !item.line.isEmpty {
                Text(item.line)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(4)
            }
            if let left = HubStore.timeLeft(item, lang: lang) {
                Text(left)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(item.actions, id: \.self) { action in
                    Button(lang.s("hub.action." + action)) { tapped(item, action) }
                        .buttonStyle(.bordered)
                        .tint(action == "yes" || action == "accept" || action == "activate" ? Theme.Colors.accent : nil)
                }
            }
            .font(Theme.Typography.caption.weight(.semibold))
        }
        .padding(.vertical, Theme.Spacing.xs)
    }

    private func tapped(_ item: HubItem, _ action: String) {
        if action == "open" {
            open(item)
        } else if HubStore.asksFirst(item, action: action) {
            asking = HubAsk(item: item, action: action)
        } else {
            Task { await act(item, action) }
        }
    }

    private func act(_ item: HubItem, _ action: String) async {
        if let reply = await store.act(item, action: action, api: state.api), !reply.isEmpty {
            NoticeCenter.shared.post(reply)
        }
    }

    /// Where an item is opened: a fill in Sandy's browser, a task's results on the Tasks screen,
    /// the rest (background work, a question to choose in) in the chat.
    private func open(_ item: HubItem) {
        switch item.kind {
        case "fill": DeepLinkRouter.shared.ask(.browserLive(item.id))
        case "result": DeepLinkRouter.shared.ask(.scheduledTasks)
        default: DeepLinkRouter.shared.ask(.chat)
        }
        dismiss()
    }
}

/// An action waiting on the system's dialog.
private struct HubAsk: Identifiable {
    let item: HubItem
    let action: String
    var id: String { item.kind + item.id + action }
}

/// The hub opened from a link or a notification, with its own store.
struct HubScreen: View {
    @StateObject private var store = HubStore()

    var body: some View { HubView(store: store) }
}

/// The bell on Today: the hub's count on it, read when Today shows and on every change.
struct HubBell: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: HubStore

    var body: some View {
        NavigationLink { HubView(store: store) } label: {
            Image(systemName: unseen > 0 ? "bell.badge" : "bell")
                .overlay(alignment: .topTrailing) {
                    if unseen > 0 {
                        Text(count)
                            .font(.caption2.weight(.bold))
                            .foregroundColor(.white)
                            .padding(.horizontal, 4)
                            .background(Capsule().fill(Theme.Colors.accent))
                            .offset(x: 8, y: -8)
                            .contentTransition(.numericText())
                    }
                }
        }
        .accessibilityLabel(lang.s("hub.title"))
        .accessibilityValue(unseen > 0 ? String(format: lang.s("hub.bellCount"), count) : "")
        .task { await store.refresh(api: state.api) }
        .modifier(HubFollow(store: store, ticking: false))
    }

    private var unseen: Int { store.count }
    private var count: String { unseen.formatted(.number.locale(AppLocale.current)) }
}

/// A change made anywhere else shows here at once: after a chat turn or a call, on the server's
/// `{"sync": "hub"}` push, back in the front, and every `HubFollow.every` while the hub is open.
struct HubFollow: ViewModifier {
    static let every: Duration = .seconds(20)
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: HubStore
    /// The hub itself reads again on a timer; the bell only on a change.
    var ticking = true

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyHubChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onChange(of: phase) { _, now in
                if now == .active { Task { await store.refresh(api: state.api) } }
            }
            .task {
                while ticking, !Task.isCancelled {
                    try? await Task.sleep(for: Self.every)
                    if Task.isCancelled { break }
                    if phase == .active { await store.refresh(api: state.api) }
                }
            }
    }
}

/// Nothing in the hub: a calm word that all is answered, and what will show here when it is not.
private struct HubEmpty: View {
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            Image(systemName: "tray")
                .font(.system(size: Theme.Icon.lg, weight: .medium))
                .foregroundColor(Theme.Colors.accent)
                .frame(width: Theme.Icon.xl * 1.6, height: Theme.Icon.xl * 1.6)
                .background(Theme.Colors.accent.opacity(0.12), in: Circle())
                .accessibilityHidden(true)
            Text(lang.s("hub.empty"))
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
            Text(lang.s("hub.emptyHint"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.xl)
        .accessibilityElement(children: .combine)
    }
}
