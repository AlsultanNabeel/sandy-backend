import SwiftUI

/// سجل المحادثات: محادثة جديدة، القديمة حسب اليوم، والبحث فيها، وكيف بتوصله ردودها (صوت، من الروبوت).

struct ChatHistoryPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: ChatStore

    @State private var query = ""
    @State private var hits: [ConversationHit] = []
    /// The words `hits` answers: with nothing found for them, the page says so.
    @State private var searched = ""
    @State private var searchTask: Task<Void, Never>?
    /// The chat being renamed.
    @State private var renameTarget: ConversationMeta?
    /// Her replies read aloud: a setting changed once a month, so it lives here, not on the chat.
    @AppStorage("sandy_voice_replies") private var voiceReplies = true
    @ObservedObject private var robot = RobotVoice.shared

    var body: some View {
        SandyList { content }
            .searchable(text: $query, prompt: lang.s("chat.searchPlaceholder"))
            .navigationTitle(lang.s("chat.history"))
            .onChange(of: query) { scheduleSearch() }
            .task { await store.loadList(api: state.api) }
            .smallSheet(item: $renameTarget) { c, close in
                RenameCard(heading: lang.s("chat.renameTitle"), placeholder: lang.s("chat.renamePlaceholder"),
                           current: c.title, dismiss: close) { name in
                    Task { await store.rename(api: state.api, id: c.id, title: name) }
                }
            }
    }

    private var typed: String { query.trimmingCharacters(in: .whitespaces) }

    @ViewBuilder
    private var content: some View {
        if typed.isEmpty {
            SandyButton(title: lang.s("chat.new")) {
                store.startNew(api: state.api)
                dismiss()
            }
            if store.conversations.isEmpty {
                QuietNote(lang.s("chat.historyEmpty"))
            }
            ForEach(grouped, id: \.0) { bucket, convs in
                SandySection(lang.s("chat.\(bucket)")) { CardRows(convs, icons: false) { conversation($0) } }
            }
            SandySection(lang.s("chat.howSheAnswers")) {
                Toggle(isOn: $voiceReplies) { SandyRow(icon: "speaker.wave.2", title: lang.s("chat.readAloud")) }
                    .cardRow(last: false)
                Toggle(isOn: Binding(get: { robot.on }, set: { _ in Task { await robot.toggle(api: state.api) } })) {
                    SandyRow(icon: "hifispeaker", title: lang.s("chat.robotVoice.turnOn"))
                }
                .disabled(robot.saving)
                .cardRow(first: false)
            }
        } else if searched == typed, hits.isEmpty {
            EmptyStage(line: lang.s("chat.searchEmpty"), mood: "curious")
        } else {
            CardRows(hits, icons: false) { h in
                Button { open(h.id) } label: { SandyRow(title: named(h.title), detail: h.snippet) }
                    .buttonStyle(.row)
            }
        }
    }

    private func conversation(_ c: ConversationMeta) -> some View {
        Button { open(c.id) } label: { SandyRow(title: named(c.title)) }
            .buttonStyle(.row)
            .task { await store.loadOlder(api: state.api, after: c.id) }
            .swipeActions(edge: .trailing, allowsFullSwipe: true) { delete(c) }
            .swipeActions(edge: .leading) { rename(c).tint(Theme.Colors.body) }
            .contextMenu {
                rename(c)
                delete(c)
            }
    }

    private func rename(_ c: ConversationMeta) -> some View {
        Button { renameTarget = c } label: { Label(lang.s("chat.rename"), systemImage: "pencil") }
    }

    private func delete(_ c: ConversationMeta) -> some View {
        Button(role: .destructive) {
            Task { await store.delete(api: state.api, id: c.id) }
        } label: { Label(lang.s("chat.delete"), systemImage: "trash") }
            .tint(Theme.Colors.deep)
    }

    private func named(_ title: String) -> String { title.isEmpty ? lang.s("chat.untitled") : title }

    private func open(_ id: String) {
        Task {
            await store.open(api: state.api, id: id)
            dismiss()
        }
    }

    private func scheduleSearch() {
        searchTask?.cancel()
        let q = typed
        guard !q.isEmpty else { hits = []; searched = ""; return }
        searchTask = Task {
            // مهلة صغيرة (debounce) حتى ما نبحث كل حرف.
            try? await Task.sleep(nanoseconds: 250_000_000)
            if Task.isCancelled { return }
            if let r = try? await state.api.searchConversations(q: q), !Task.isCancelled {
                hits = r
                searched = q
            }
        }
    }

    /// المحادثات مجمّعة زمنيًا (اليوم/أمس/الأسبوع/أقدم)، فاضي تُحذف، والترتيب محفوظ.
    private var grouped: [(String, [ConversationMeta])] {
        let order = ["today", "yesterday", "week", "older"]
        var map: [String: [ConversationMeta]] = [:]
        for c in store.conversations {
            map[bucket(c.updatedAt), default: []].append(c)
        }
        return order.compactMap { key in
            guard let convs = map[key], !convs.isEmpty else { return nil }
            return (key, convs)
        }
    }

    private func bucket(_ iso: String) -> String {
        guard let d = NotificationManager.parseISO(iso) else { return "older" }
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "today" }
        if cal.isDateInYesterday(d) { return "yesterday" }
        if let days = cal.dateComponents([.day], from: d, to: Date()).day, days < 7 { return "week" }
        return "older"
    }
}
