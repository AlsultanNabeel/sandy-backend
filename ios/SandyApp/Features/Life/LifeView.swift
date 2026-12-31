import SwiftUI

/// حياتي: everything he keeps, in one page: what he spent this month, his lists as squares with how
/// much is open in each, and the rest as rows. The field on top searches all of it.
struct LifeView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var reminders = SchedulesStore()
    @StateObject private var future = SchedulesStore(kind: "message_to_future_self")
    @StateObject private var people = PeopleStore()
    @StateObject private var finder = LifeSearchStore()
    @State private var search = ""

    private var query: String { search.trimmingCharacters(in: .whitespaces) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if query.isEmpty { everything } else { LifeSearchResults(query: query, finder: finder) }
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.md)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(SandyBackground())
        .navigationTitle(lang.s("tabs.life"))
        .toolbarTitleDisplayMode(.inlineLarge)
        .toolbar { AccountButton() }
        // Always shown: a search field that slides in on the same pull as the refresh made the
        // page jump.
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s("life.search"))
        .task(id: query) {
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            await finder.search(api: state.api, query, lists: kinds.lists.map(\.name))
        }
        .task { await load() }
        .pullToRefresh { await load() }
        .refreshOnReturn { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            finder.forget()
            Task { await load() }
        }
    }

    @ViewBuilder private var everything: some View {
        NavigationLink { SpendingPage() } label: { SpendingCard(stats: life.stats, opens: true) }
            .buttonStyle(PressScale())
        PageGroup(title: lang.s("life.lists")) {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: Theme.Spacing.gap), count: 2),
                      spacing: Theme.Spacing.gap) {
                ForEach(lists) { ListTile(kind: $0) }
                LifeTile(icon: "bell", title: lang.s("blocks.reminders"), count: reminders.items.count) {
                    SchedulesView()
                }
                LifeTile(icon: "envelope", title: lang.s("blocks.future"), count: future.items.count) {
                    SchedulesView(kind: "message_to_future_self")
                }
            }
        }
        CardGroup(title: lang.s("life.kept")) {
            if state.showsPeople {
                row("person.2", "life.people", count: people.people.count) { PeopleView() }
            }
            row("photo.on.rectangle", "sandy.photos") { PhotosView() }
            if state.showsTables || state.showsBoards {
                row("tablecells", "life.tablesPages") { TablesIndexView() }
            }
            if state.showsListen { row("ear", "life.listened") { ListenView() } }
            row("clock.arrow.circlepath", "life.log") { LogView() }
        }
        .buttonStyle(.row)
        LifePageCanvas()
    }

    private func row<Page: View>(_ icon: String, _ title: String, count: Int = 0,
                                 @ViewBuilder page: @escaping () -> Page) -> some View {
        NavigationLink(destination: page) {
            SandyRow(icon: icon, title: lang.s(title), value: count > 0 ? AppLocale.number(count) : nil)
        }
    }

    /// His lists, then the projects Sandy keeps from chat («project:<name>»).
    private var lists: [BlockKind] {
        kinds.lists + life.projects.map { list in
            let name = String(list.dropFirst("project:".count))
            return BlockKind(name: list, block: .list, labels: ["ar": name, "en": name],
                             icon: "folder", prefix: false)
        }
    }

    private func load() async {
        async let a: Void = life.load(api: state.api, withProjects: true)
        async let b: Void = reminders.load(api: state.api)
        async let c: Void = future.load(api: state.api)
        async let d: Void = state.showsPeople ? people.load(api: state.api) : ()
        async let e: Void = kinds.load(api: state.api)
        _ = await (a, b, c, d, e)
    }
}

/// One thing he keeps as a square: its symbol, how much is in it, and its name.
private struct LifeTile<Page: View>: View {
    let icon: String
    let title: String
    let count: Int
    @ViewBuilder let page: () -> Page

    var body: some View {
        NavigationLink(destination: page) {
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                HStack {
                    TileBadge(icon: icon)
                    Spacer(minLength: Theme.Spacing.sm)
                    if count > 0 {
                        Text(AppLocale.number(count))
                            .font(Theme.Typography.heading)
                            .foregroundColor(Theme.Colors.eye)
                            .contentTransition(.numericText())
                    }
                }
                Text(verbatim: title)
                    .font(Theme.Typography.strong)
                    .foregroundColor(Theme.Colors.eye)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .padding(Theme.Spacing.md)
            .frame(maxWidth: .infinity, minHeight: 104, alignment: .leading)
            .cardSurface()
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
    }
}

/// One list as a square: how many are open in it; for habits, today's not kept yet.
private struct ListTile: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store: ItemsStore
    let kind: BlockKind

    init(kind: BlockKind) {
        self.kind = kind
        _store = StateObject(wrappedValue: ItemsStore(list: kind.name))
    }

    private var open: Int {
        store.isHabits ? store.today.filter { store.checkedToday[$0.id] == nil }.count : store.items.count
    }

    var body: some View {
        LifeTile(icon: kind.icon, title: kind.label(lang.lang), count: open) { ItemsView(kind: kind) }
            .accessibilityIdentifier("list." + kind.name)
            .task { await store.load(api: state.api) }
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await store.load(api: state.api) }
            }
    }
}

/// The built-in page `life` (`UI_CUSTOMIZATION.md`): any feature, device, part of another page
/// or page of his that he put on My Life, in his order and sizes, under everything he keeps.
/// Devices are read only when one is on the page.
private struct LifePageCanvas: View {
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

/// His tables and pages, by name.
struct TablesIndexView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var boards = BoardsStore()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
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
