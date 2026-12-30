import SwiftUI

/// Everything he keeps, a row each on «كل حياتي»: spending, his lists with what is open in them,
/// reminders and messages to the future, people, tables and pages, photos. A row's button sets
/// `route` for the screen to push.
struct LifeRows: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    let stats: LifeStats
    let projects: [String]
    @Binding var route: LifeRoute?
    @StateObject private var reminders = SchedulesStore()
    @StateObject private var people = PeopleStore()

    var body: some View {
        Group {
            row("creditcard", lang.s("life.stat.spent"), value: AppLocale.number(Int(stats.spent.rounded())), .expenses)
            ForEach(lists) { kind in ListRow(kind: kind, route: $route) }
            row("bell", lang.s("blocks.reminders"), detail: reminders.items.first?.text,
                value: count(reminders.items.count), .reminders)
                .task {
                    async let a: Void = reminders.load(api: state.api)
                    async let b: Void = state.showsPeople ? people.load(api: state.api) : ()
                    _ = await (a, b)
                }
            row("envelope", lang.s("blocks.future"), .future)
            if state.showsPeople {
                row("person.2", lang.s("life.people"), detail: people.people.prefix(3).map(\.name)
                    .joined(separator: lang.s("common.listSeparator")), value: count(people.people.count), .people)
            }
            if state.showsTables || state.showsBoards { row("tablecells", lang.s("life.tablesPages"), .tables) }
            row("photo.on.rectangle", lang.s("sandy.photos"), .photos)
        }
    }

    private func count(_ n: Int) -> String? { n > 0 ? AppLocale.number(n) : nil }

    private func row(_ icon: String, _ title: String, detail: String? = nil, value: String? = nil,
                     _ to: LifeRoute) -> some View {
        Button { route = to } label: { SandyRow(icon: icon, title: title, detail: detail, value: value) }
    }

    /// His lists, then the projects Sandy keeps from chat («project:<name>»).
    private var lists: [BlockKind] {
        kinds.lists + projects.map { list in
            let name = String(list.dropFirst("project:".count))
            return BlockKind(name: list, block: .list, labels: ["ar": name, "en": name],
                             icon: "folder", prefix: false)
        }
    }
}

/// One list: how many are open, and the first of them in words.
private struct ListRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store: ItemsStore
    let kind: BlockKind
    @Binding var route: LifeRoute?

    init(kind: BlockKind, route: Binding<LifeRoute?>) {
        self.kind = kind
        _route = route
        _store = StateObject(wrappedValue: ItemsStore(list: kind.name))
    }

    /// Open ones; for habits, today's not kept yet.
    private var open: [ListItem] {
        store.isHabits ? store.today.filter { store.checkedToday[$0.id] == nil } : store.items
    }

    var body: some View {
        Button { route = .list(kind) } label: {
            SandyRow(icon: kind.icon, title: kind.label(lang.lang),
                     detail: open.prefix(3).map(\.text).joined(separator: lang.s("common.listSeparator")),
                     value: open.isEmpty ? nil : AppLocale.number(open.count))
        }
        .task { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
    }
}
