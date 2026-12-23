import SwiftUI

// ورقة سجل المحادثات (قائمة + بحث + جديد)

struct ChatHistorySheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: ChatStore

    @State private var query = ""
    @State private var hits: [ConversationHit] = []
    @State private var searchTask: Task<Void, Never>?
    /// The chat being renamed, in a bubble.
    @State private var renameTarget: ConversationMeta?
    /// Her replies read aloud: a setting changed once a month, so it lives here, not on the chat.
    @AppStorage("sandy_voice_replies") private var voiceReplies = true

    var body: some View {
        SandySheet(title: lang.s("chat.history"),
                   action: SheetAction(title: lang.s("chat.new"), symbol: "square.and.pencil") {
                       store.startNew(api: state.api)
                       dismiss()
                   },
                   detents: [.large], scrolls: false) {
            VStack(spacing: Theme.Spacing.sm) {
                Toggle(isOn: $voiceReplies) {
                    Label(lang.s("chat.readAloud"), systemImage: voiceReplies ? "speaker.wave.2" : "speaker.slash")
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.primaryText)
                }
                .tint(Theme.Colors.accent)
                .sheetField()
                HStack(spacing: Theme.Spacing.sm) {
                    Image(systemName: "magnifyingglass")
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .accessibilityHidden(true)
                    TextField(lang.s("chat.searchPlaceholder"), text: $query)
                        .submitLabel(.search)
                    if !query.isEmpty {
                        Button { query = "" } label: {
                            Image(systemName: "xmark.circle.fill")
                                .foregroundColor(Theme.Colors.tertiaryText)
                                .frame(minWidth: 44, minHeight: 44)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(lang.s("common.clear"))
                    }
                }
                .sheetField()
            }
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.top, Theme.Spacing.sm)
            content
        }
        .onChange(of: query) { scheduleSearch() }
        .task { await store.loadList(api: state.api) }
        .bubble(item: $renameTarget) { c, close in
            RenameCard(heading: lang.s("chat.renameTitle"), placeholder: lang.s("chat.renamePlaceholder"),
                       current: c.title, dismiss: close) { name in
                Task { await store.rename(api: state.api, id: c.id, title: name) }
            }
        }
        // The sheet covers the tabs' undo bar, so it shows its own.
        .undoOverlay(bottom: Theme.Spacing.md)
    }

    private func beginRename(_ c: ConversationMeta) {
        renameTarget = c
    }

    @ViewBuilder
    private var content: some View {
        if query.trimmingCharacters(in: .whitespaces).isEmpty {
            if store.conversations.isEmpty {
                emptyView
            } else {
                List {
                    ForEach(grouped, id: \.0) { bucket, convs in
                        Section {
                            ForEach(convs) { c in
                                Button { open(c.id) } label: { row(c.title, sub: "") }
                                    .task { await store.loadOlder(api: state.api, after: c.id) }
                                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                        Button(role: .destructive) {
                                            Task { await store.delete(api: state.api, id: c.id) }
                                        } label: { Label(lang.s("chat.delete"), systemImage: "trash") }
                                    }
                                    .swipeActions(edge: .leading) {
                                        Button { beginRename(c) } label: {
                                            Label(lang.s("chat.rename"), systemImage: "pencil")
                                        }
                                        .tint(Theme.Colors.accent)
                                    }
                                    .contextMenu {
                                        Button { beginRename(c) } label: {
                                            Label(lang.s("chat.rename"), systemImage: "pencil")
                                        }
                                        Button(role: .destructive) {
                                            Task { await store.delete(api: state.api, id: c.id) }
                                        } label: { Label(lang.s("chat.delete"), systemImage: "trash") }
                                    }
                                    .listRowBackground(Color.clear)
                                    .listRowSeparatorTint(Theme.Colors.hairline)
                            }
                        } header: {
                            Text(lang.s("chat.\(bucket)"))
                                .font(Theme.Typography.caption)
                                .foregroundColor(Theme.Colors.tertiaryText)
                        }
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }
        } else {
            List {
                ForEach(hits) { h in
                    Button { open(h.id) } label: { row(h.title, sub: h.snippet) }
                        .listRowBackground(Color.clear)
                        .listRowSeparatorTint(Theme.Colors.hairline)
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
        }
    }

    private var emptyView: some View {
        VStack(spacing: Theme.Spacing.lg) {
            Image(systemName: "bubble.left.and.bubble.right")
                .scaledFont(Theme.Icon.xl, relativeTo: .largeTitle)
                .foregroundColor(Theme.Colors.tertiaryText)
            Text(lang.s("chat.historyEmpty"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func row(_ title: String, sub: String) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(title.isEmpty ? lang.s("chat.untitled") : title)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
            if !sub.isEmpty {
                Text(sub)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .contentShape(Rectangle())
    }

    private func open(_ id: String) {
        Task {
            await store.open(api: state.api, id: id)
            dismiss()
        }
    }

    private func scheduleSearch() {
        searchTask?.cancel()
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { hits = []; return }
        searchTask = Task {
            // مهلة صغيرة (debounce) حتى ما نبحث كل حرف.
            try? await Task.sleep(nanoseconds: 250_000_000)
            if Task.isCancelled { return }
            if let r = try? await state.api.searchConversations(q: q) { hits = r }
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
        guard let d = parseISO(iso) else { return "older" }
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "today" }
        if cal.isDateInYesterday(d) { return "yesterday" }
        if let days = cal.dateComponents([.day], from: d, to: Date()).day, days < 7 { return "week" }
        return "older"
    }

    // Built once: `grouped` parses every row's date on each render, and a
    // formatter per call made opening the history sheet visibly slower.
    private static let isoFractional: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()
    private static let isoPlain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    private func parseISO(_ iso: String) -> Date? {
        Self.isoFractional.date(from: iso) ?? Self.isoPlain.date(from: iso)
    }
}

// MARK: - مؤشّر "ساندي تكتب…" بنقاط متحرّكة

/// فقاعة صغيرة بنفس ستايل فقاعة ساندي، فيها ثلاث نقاط تنبض بالتتابع —
/// تعطي إحساس إن ساندي تفكّر/تكتب أثناء الانتظار (الردود تاخذ ثواني).
