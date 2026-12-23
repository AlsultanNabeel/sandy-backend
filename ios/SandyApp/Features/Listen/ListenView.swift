import SwiftUI

/// «جلسات الاستماع» (owner, 16 Dec): what she heard while silent on a call, newest first. Each row
/// is its title (or when it was), its length and whether it is kept; it opens a sheet with the
/// summary, the points, the suggested tasks and the words, and the three things she does from
/// talk: keep it as a note, drop it, add its tasks. Sessions go thirty days after they end.
struct ListenView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = ListenStore()
    @State private var open: ListenSession?

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice).listRowBackground(Color.clear)
            }
            Section {
                if store.sessions.isEmpty && !store.loading {
                    Text(lang.s("listen.empty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.sessions) { session in
                    row(session)
                        .contentShape(Rectangle())
                        .onTapGesture { open = session }
                        .accessibilityAddTraits(.isButton)
                }
            } footer: {
                Text(lang.s("listen.kept"))
            }
        }
        .overlay { if store.loading && store.sessions.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("listen.title"))
        .navigationBarTitleDisplayMode(.inline)
        .sheet(item: $open) { session in
            ListenSessionSheet(session: session, store: store)
                .environmentObject(state)
                .environmentObject(lang)
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func row(_ session: ListenSession) -> some View {
        HStack(alignment: .top, spacing: Theme.Spacing.md) {
            KindIcon(symbol: "ear", color: Theme.Kinds.quiet)
            VStack(alignment: .leading, spacing: 4) {
                Text(ListenText.title(session, lang))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                    .lineLimit(2)
                Text(ListenText.line(session, lang))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The words a session shows by, shared by the list and the sheet.
@MainActor
enum ListenText {
    static func when(_ session: ListenSession) -> String {
        guard let at = NotificationManager.parseISO(session.startedAt) else { return "" }
        return AppLocale.dateTime(at, dateStyle: .medium, timeStyle: .short)
    }

    static func title(_ session: ListenSession, _ lang: LanguageManager) -> String {
        if !session.title.isEmpty { return session.title }
        let at = when(session)
        return at.isEmpty ? lang.s("listen.untitled") : at
    }

    /// «١٠ د · من الروبوت · محفوظة».
    static func line(_ session: ListenSession, _ lang: LanguageManager) -> String {
        var parts = [AppLocale.minutes(session.minutes, short: true)]
        let at = when(session)
        if !session.title.isEmpty, !at.isEmpty { parts.insert(at, at: 0) }
        parts.append(lang.s(session.channel == "robot" ? "listen.fromRobot" : "listen.fromPhone"))
        if session.saved { parts.append(lang.s("listen.saved")) }
        return parts.joined(separator: " · ")
    }
}

/// One session: its summary, points, tasks and words, read from the server when opened.
private struct ListenSessionSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var askingDiscard = false
    @Environment(\.dismiss) private var dismiss
    let session: ListenSession
    @ObservedObject var store: ListenStore
    @State private var full: ListenSession?
    @State private var showWords = false

    private var shown: ListenSession { full ?? session }

    var body: some View {
        SandySheet(title: ListenText.title(shown, lang), detents: [.large]) {
            Text(ListenText.line(shown, lang))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            if !store.notice.isEmpty { SandyNotice(store.notice) }
            if !shown.summary.isEmpty {
                Text(shown.summary)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
            }
            if !shown.points.isEmpty {
                SectionHeader(title: lang.s("listen.points"))
                ForEach(shown.points, id: \.self) { point in
                    Text("• " + point)
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.primaryText)
                }
            }
            if !shown.tasks.isEmpty { tasks }
            actions
            if !shown.lines.isEmpty { words }
        }
        .task { full = try? await state.api.listenSession(id: session.id) }
    }

    private var tasks: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            SectionHeader(title: lang.s("listen.tasks"))
            ForEach(shown.tasks) { task in
                HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                    Image(systemName: task.added ? "checkmark.circle.fill" : "circle")
                        .foregroundColor(task.added ? Theme.Colors.success : Theme.Colors.tertiaryText)
                        .accessibilityHidden(true)
                    Text(task.due.isEmpty ? task.text : task.text + " (" + task.due + ")")
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.primaryText)
                    Spacer(minLength: 0)
                    if !task.added {
                        Button(lang.s("listen.addOne")) { run { try await state.api.addListenTasks(id: session.id,
                                                                                                   which: [task.n]) } }
                            .font(Theme.Typography.caption)
                            .disabled(store.working)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private var actions: some View {
        VStack(spacing: Theme.Spacing.sm) {
            if shown.tasksLeft.count > 1 {
                actionButton("listen.addAll") {
                    try await state.api.addListenTasks(id: session.id, which: shown.tasksLeft.map(\.n))
                }
            }
            if !shown.saved {
                actionButton("listen.save") { try await state.api.saveListen(id: session.id) }
                Button(role: .destructive) { askingDiscard = true } label: {
                    Text(lang.s("listen.discard")).frame(maxWidth: .infinity, minHeight: 44)
                }
                .disabled(store.working)
                .confirmationDialog(lang.s("listen.discardAsk"), isPresented: $askingDiscard,
                                    titleVisibility: .visible) {
                    Button(lang.s("listen.discard"), role: .destructive) {
                        Task {
                            if await store.act(api: state.api, { try await state.api.discardListen(id: session.id) }) {
                                dismiss()
                            }
                        }
                    }
                    Button(lang.s("common.cancel"), role: .cancel) {}
                }
            }
        }
    }

    private func actionButton(_ key: String, _ call: @escaping () async throws -> ListenOutcome) -> some View {
        Button { run(call) } label: {
            Text(lang.s(key))
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.onAccent)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Theme.Colors.accent))
        }
        .buttonStyle(PressScale())
        .disabled(store.working)
    }

    private func run(_ call: @escaping () async throws -> ListenOutcome) {
        Task {
            _ = await store.act(api: state.api, call)
            full = try? await state.api.listenSession(id: session.id)
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Button(lang.s(showWords ? "listen.hideWords" : "listen.showWords")) { showWords.toggle() }
                .font(Theme.Typography.callout)
            if showWords {
                ForEach(Array(shown.lines.enumerated()), id: \.offset) { _, line in
                    Text(line)
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .textSelection(.enabled)
                }
            }
        }
    }
}
