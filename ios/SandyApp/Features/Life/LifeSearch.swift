import SwiftUI

/// What a search on My Life found outside the log (the log is searched on the server).
struct LifeFound: Equatable {
    var items: [ListItem] = []
    var reminders: [ScheduleItem] = []
    var people: [Person] = []
    var tables: [SandyTable] = []

    var isEmpty: Bool { items.isEmpty && reminders.isEmpty && people.isEmpty && tables.isEmpty }

    static func matching(_ query: String, items: [ListItem], reminders: [ScheduleItem],
                         people: [Person], tables: [SandyTable]) -> LifeFound {
        LifeFound(
            items: items.filter { !$0.done && matches($0.text, query) },
            reminders: reminders.filter { matches($0.text, query) },
            people: people.filter { p in ([p.name, p.relation, p.work] + p.notes).contains { matches($0, query) } },
            tables: tables.filter { matches($0.name, query) })
    }

    /// As he'd type it: case and marks ignored, and the Arabic letters people write either
    /// way (أ إ آ ا, ة ه, ى ي) read as one.
    static func matches(_ text: String, _ query: String) -> Bool {
        let q = fold(query)
        return !q.isEmpty && fold(text).contains(q)
    }

    private static func fold(_ s: String) -> String {
        var out = s.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        for (from, to) in [("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")] {
            out = out.replacingOccurrences(of: from, with: to)
        }
        return out.trimmingCharacters(in: .whitespaces)
    }
}

/// Loads what My Life's search looks in once per search, then matches each typed letter
/// on the phone.
@MainActor
final class LifeSearchStore: ObservableObject {
    @Published private(set) var found = LifeFound()
    private var items: [ListItem] = []
    private var reminders: [ScheduleItem] = []
    private var people: [Person] = []
    private var tables: [SandyTable] = []
    private var loaded = false
    private var loading: Task<Void, Never>?
    /// Moved by `forget`: what was asked before a change does not count as loaded.
    private var asked = 0

    /// The next search loads again: something changed.
    func forget() {
        loaded = false
        loading = nil
        asked += 1
    }

    /// `lists`: his list kinds' names; the projects Sandy keeps are added here.
    func search(api: APIClient, _ query: String, lists: [String]) async {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { found = LifeFound(); return }
        if !loaded {
            // Its own task: the next letter cancels this search, and what is on its way still
            // serves that letter's.
            let task = loading ?? Task { await load(api: api, lists: lists) }
            loading = task
            await task.value
            if loading == task { loading = nil }
        }
        guard !Task.isCancelled else { return }
        found = LifeFound.matching(q, items: items, reminders: reminders, people: people, tables: tables)
    }

    /// Only a whole answer is kept for the letters after: a part that did not come (no network)
    /// keeps what was there, and the next letter asks again.
    private func load(api: APIClient, lists: [String]) async {
        let turn = asked
        async let r = Self.answer { try await api.schedules() }
        async let p = Self.answer { try await api.people().people }
        async let t = Self.answer { try await api.tables() }
        let projects = await Self.answer { try await api.projectLists() }
        var rows: [ListItem] = []
        var whole = projects != nil
        await withTaskGroup(of: [ListItem]?.self) { group in
            for list in lists + (projects ?? []) {
                group.addTask { await Self.answer { try await api.listItems(list, done: false) } }
            }
            for await part in group {
                rows += part ?? []
                if part == nil { whole = false }
            }
        }
        let (gotReminders, gotPeople, gotTables) = await (r, p, t)
        guard turn == asked else { return }
        if whole || items.isEmpty { items = rows }
        reminders = gotReminders ?? reminders
        people = gotPeople ?? people
        tables = gotTables ?? tables
        loaded = whole && gotReminders != nil && gotPeople != nil && gotTables != nil
    }

    /// nil when it did not come; a part his account does not have (404, 403) is an empty one.
    private nonisolated static func answer<T: Sendable>(_ call: @Sendable () async throws -> [T]) async -> [T]? {
        do { return try await call() } catch let error as APIError where [403, 404].contains(error.status) {
            return []
        } catch { return nil }
    }
}

/// The search's finds above the log's: lists, reminders, people, tables, each opening its place.
struct LifeSearchResults: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    let found: LifeFound

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
            if !found.people.isEmpty {
                group(lang.s("life.people")) {
                    ForEach(found.people) { p in
                        link(p.name, detail: p.line, symbol: "person.fill", color: Theme.Kinds.people) {
                            PeopleView()
                        }
                    }
                }
            }
            if !found.items.isEmpty {
                group(lang.s("life.lists")) {
                    ForEach(found.items) { item in
                        let kind = kinds.kindOrBare(item.list, .list)
                        link(item.text, detail: kind.label(lang.lang), symbol: kind.icon,
                             color: Theme.Kinds.color(item.list)) { ItemsView(kind: kind) }
                    }
                }
            }
            if !found.reminders.isEmpty {
                group(lang.s("blocks.reminders")) {
                    ForEach(found.reminders) { r in
                        link(r.text, detail: BlockDate.text(r.fireAt), symbol: "bell.fill",
                             color: Theme.Kinds.reminders) { SchedulesView(kind: r.kind) }
                    }
                }
            }
            if !found.tables.isEmpty {
                group(lang.s("life.tablesPages")) {
                    ForEach(found.tables) { t in
                        link(t.name, detail: String(format: lang.s("tables.rows"), AppLocale.number(t.rows)),
                             symbol: "tablecells", color: Theme.Kinds.money) { TablesIndexView() }
                    }
                }
            }
        }
    }

    private func group<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(title)
                .scaledFont(13, weight: .semibold)
                .foregroundColor(Theme.Colors.tertiaryText)
                .accessibilityAddTraits(.isHeader)
            VStack(spacing: 0) { content() }
                .padding(.horizontal, Theme.Spacing.md)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(Theme.Colors.card))
        }
    }

    private func link<Destination: View>(_ title: String, detail: String?, symbol: String, color: Color,
                                         @ViewBuilder to destination: @escaping () -> Destination) -> some View {
        NavigationLink { destination() } label: {
            HStack(spacing: Theme.Spacing.md) {
                KindIcon(symbol: symbol, color: color)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(Theme.Typography.body).foregroundColor(Theme.Colors.primaryText)
                    if let detail, !detail.isEmpty {
                        Text(detail).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                    }
                }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 52)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}
