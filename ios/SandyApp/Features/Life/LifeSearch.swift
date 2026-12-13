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

    /// The next search loads again: something changed.
    func forget() { loaded = false }

    /// `lists`: his list kinds' names; the projects Sandy keeps are added here.
    func search(api: APIClient, _ query: String, lists: [String]) async {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { found = LifeFound(); return }
        if !loaded {
            async let r = api.schedules()
            async let p = api.people()
            async let t = api.tables()
            let all = lists + ((try? await api.projectLists()) ?? [])
            var rows: [ListItem] = []
            await withTaskGroup(of: [ListItem].self) { group in
                for list in all { group.addTask { (try? await api.listItems(list, done: false)) ?? [] } }
                for await part in group { rows += part }
            }
            items = rows
            reminders = (try? await r) ?? []
            people = (try? await p)?.people ?? []
            tables = (try? await t) ?? []
            loaded = true
        }
        guard !Task.isCancelled else { return }
        found = LifeFound.matching(q, items: items, reminders: reminders, people: people, tables: tables)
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
