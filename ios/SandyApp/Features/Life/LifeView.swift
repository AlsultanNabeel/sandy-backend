import SwiftUI

/// حياتي: her, what he spent this month against his limit, and three numbers of what waits for him
/// (shopping, reminders, people). Everything else he keeps is behind «كل حياتي», the search too.
struct LifeView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var shopping = ItemsStore(list: "shopping")
    @StateObject private var reminders = SchedulesStore()
    @StateObject private var people = PeopleStore()
    @State private var route: LifeRoute?
    @State private var height: CGFloat = 0

    private var budget: Double? { life.stats.budget.flatMap { $0 > 0 ? $0 : nil } }

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.lg) {
                SandyScene(mood: "focused")
                Button { route = .expenses } label: { spending }
                    .buttonStyle(PressScale())
                    .padding(.horizontal, Theme.Spacing.lg)
                numbers
                Spacer(minLength: 0)
                Button { route = .all(searching: false) } label: {
                    HStack(spacing: Theme.Spacing.sm) {
                        Text(lang.s("life.all"))
                        Image(systemName: "chevron.forward").symbol(Theme.Icon.sm)
                    }
                }
                .buttonStyle(.sandyLink)
                .padding(.bottom, Theme.Spacing.md)
            }
            .frame(minHeight: height)
        }
        .scrollBounceBehavior(.basedOnSize)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        .overlay(alignment: .topTrailing) {
            Button { route = .all(searching: true) } label: { Image(systemName: "magnifyingglass").cornerButton() }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("life.search"))
                .padding(.horizontal, Theme.Spacing.md)
        }
        .background(SandyBackground())
        .toolbar(.hidden, for: .navigationBar)
        .navigationDestination(item: $route) { $0.destination }
        .task { await load() }
        .pullToRefresh { await load() }
        .refreshOnReturn { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in Task { await load() } }
    }

    private var spending: some View {
        VStack(spacing: Theme.Spacing.md) {
            StageWords(caption: lang.s("life.stat.spent"), title: AppLocale.number(Int(life.stats.spent.rounded())),
                       isNumber: true,
                       line: budget.map {
                           String(format: lang.s("life.ofBudget"), AppLocale.number(Int($0.rounded())))
                       })
            if let budget { BudgetLine(share: life.stats.spent / budget).frame(maxWidth: 280) }
        }
        .contentShape(Rectangle())
    }

    private var numbers: some View {
        HStack(alignment: .top, spacing: 0) {
            let list = kinds.kindOrBare("shopping", .list)
            number(shopping.items.count, list.label(lang.lang)) { route = .list(list) }
            number(reminders.items.count, lang.s("blocks.reminders")) { route = .reminders }
            if state.showsPeople { number(people.people.count, lang.s("life.people")) { route = .people } }
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .padding(.top, Theme.Spacing.sm)
    }

    private func number(_ n: Int, _ name: String, open: @escaping () -> Void) -> some View {
        Button(action: open) {
            VStack(spacing: 2) {
                Text(AppLocale.number(n))
                    .font(Theme.Typography.answer)
                    .foregroundColor(Theme.Colors.eye)
                    .contentTransition(.numericText())
                Text(name).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet).lineLimit(1)
            }
            .frame(maxWidth: .infinity, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
    }

    private func load() async {
        async let a: Void = life.load(api: state.api)
        async let b: Void = shopping.load(api: state.api)
        async let c: Void = reminders.load(api: state.api)
        async let d: Void = state.showsPeople ? people.load(api: state.api) : ()
        async let e: Void = kinds.load(api: state.api)
        _ = await (a, b, c, d, e)
    }
}

/// The built-in page `life` (`UI_CUSTOMIZATION.md`): any feature, device, part of another page
/// or page of his that he put on My Life, in his order and sizes, above its rows and its log.
/// The log stays one list: its search and filters are over the whole of it (`UI_CUSTOMIZATION.md`
/// 7.3). Devices are read only when one is on the page.
struct LifePageCanvas: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var page = LayoutStore.shared.model("life")
    @StateObject private var editor = PageEditor(pageID: "life")
    @StateObject private var devices = DevicesStore()

    private var hasDevices: Bool { page.page.components.contains { $0.kind == .device } || editor.isEditing }

    var body: some View {
        DevicePage(devices: devices) { open, edit in
            PageCanvas(model: page, editor: editor, devices: devices, family: "life",
                       part: { _ in EmptyView() }, openDevice: open, editDevice: edit)
        }
        .task(id: hasDevices) {
            if hasDevices { await devices.load(api: state.api) }
        }
    }
}

/// Where a button on My Life goes. It sets this and the screen pushes it (`navigationDestination`):
/// several NavigationLinks in one list row are one tap target, and one tap pushed all of them.
enum LifeRoute: Hashable {
    case list(BlockKind)
    case reminders
    case future
    case expenses
    case people
    case tables
    case table(String)
    case board(String)
    case photos
    /// Everything he keeps and the log under it, ready to write in its search or not.
    case all(searching: Bool)

    @ViewBuilder var destination: some View {
        switch self {
        case .list(let kind): ItemsView(kind: kind)
        case .reminders: SchedulesView()
        case .future: SchedulesView(kind: "message_to_future_self")
        case .expenses: SpendingPage()
        case .people: PeopleView()
        case .tables: TablesIndexView()
        case .table(let id): OpenTable(tableID: id)
        case .board(let id): BoardView(boardID: id)
        case .photos: PhotosView()
        case .all(let searching): LogView(isLife: true, searching: searching)
        }
    }
}

/// One table opened by name from a card: its own store, the table list read first so the
/// screen knows its fields.
private struct OpenTable: View {
    @EnvironmentObject var state: AppState
    @StateObject private var store = TablesStore()
    let tableID: String

    var body: some View {
        TableView(store: store, tableID: tableID)
            .task { await store.load(api: state.api) }
    }
}

/// His tables and pages, by name.
struct TablesIndexView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var boards = BoardsStore()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                if state.showsTables { TableRows() }
                if state.showsBoards { BoardRows(store: boards) }
                DeletedPagesRow()
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .modifier(BoardsFollow(store: boards))
        .navigationTitle(lang.s("life.tablesPages"))
    }
}
