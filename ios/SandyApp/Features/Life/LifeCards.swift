import SwiftUI

/// The top of My Life: what he keeps, as cards with the things themselves in them. Spending
/// is the month's number with the limit's bar; each list shows its first open things with a
/// tick and a line to add one; reminders and messages to the future are a step away; people
/// are their initials; tables and pages their names. Each card is its own list row, and its
/// buttons set `route` for the screen to push.
struct LifeCards: View {
    @EnvironmentObject var state: AppState
    @ObservedObject private var kinds = KindsStore.shared
    let stats: LifeStats
    let projects: [String]
    @Binding var route: LifeRoute?
    let openSpending: () -> Void

    var body: some View {
        Group {
            SpendCard(stats: stats, route: $route, open: openSpending).blockRow()
            ForEach(lists) { kind in
                ListCard(kind: kind, route: $route).blockRow()
            }
            PlacesCard(route: $route).blockRow()
            if state.showsPeople { PeopleCard(route: $route).blockRow() }
            if state.showsTables || state.showsBoards { PagesCard(route: $route).blockRow() }
            PhotosCard(route: $route).blockRow()
        }
    }

    /// His lists, then the projects Sandy keeps from chat («project:<name>»).
    private var lists: [BlockKind] {
        kinds.lists + projects.map { list in
            let name = String(list.dropFirst("project:".count))
            return BlockKind(name: list, block: .list, labels: ["ar": name, "en": name],
                             icon: "folder.fill", prefix: false)
        }
    }
}

/// The card look on My Life: one level, flat, no shadow.
private extension View {
    func lifeCard() -> some View {
        padding(Theme.Spacing.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
    }
}

/// A card's title line: its icon, its name, a count when it has one, and the way in.
private struct CardHeader: View {
    @EnvironmentObject var lang: LanguageManager
    let title: String
    let symbol: String
    let color: Color
    var count: Int?
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: Theme.Spacing.sm) {
                KindIcon(symbol: symbol, color: color, size: 28 * DisplaySettings.shared.elementScale)
                Text(title)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .lineLimit(2)
                Spacer(minLength: 0)
                if let count, count > 0 {
                    Text(AppLocale.number(count))
                        .font(Theme.Typography.subheadline.monospacedDigit())
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .contentTransition(.numericText(value: Double(count)))
                }
                Image(systemName: "chevron.forward")
                    .scaledFont(13, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(count.map { $0 > 0 ? "\(title)، \(AppLocale.number($0))" : title } ?? title)
        .accessibilityAddTraits([.isButton, .isHeader])
    }
}

// MARK: - Spending

private struct SpendCard: View {
    @EnvironmentObject var lang: LanguageManager
    let stats: LifeStats
    @Binding var route: LifeRoute?
    let open: () -> Void

    private var budget: Double? { stats.budget.flatMap { $0 > 0 ? $0 : nil } }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Button(action: open) {
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(lang.s("life.stat.spent"))
                        .scaledFont(13, weight: .semibold, design: .rounded)
                        .foregroundColor(Theme.Colors.tertiaryText)
                    HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                        Text(AppLocale.number(Int(stats.spent.rounded())))
                            .scaledFont(34, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                            .monospacedDigit()
                            .foregroundColor(Theme.Colors.primaryText)
                            .contentTransition(.numericText(value: stats.spent))
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                        if let budget {
                            Text(String(format: lang.s("life.ofBudget"), AppLocale.number(Int(budget.rounded()))))
                                .font(Theme.Typography.subheadline)
                                .foregroundColor(Theme.Colors.secondaryText)
                        }
                        Spacer(minLength: 0)
                    }
                    if let budget { BudgetBar(share: stats.spent / budget) }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(PressScale())
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)

            Button { route = .expenses } label: {
                HStack(spacing: Theme.Spacing.xs) {
                    Image(systemName: "creditcard.fill").foregroundColor(Theme.Kinds.money)
                        .accessibilityHidden(true)
                    Text(lang.s("life.seeExpenses"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.primaryText)
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.forward")
                        .scaledFont(13, weight: .semibold)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .accessibilityHidden(true)
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(PressScale())
        }
        .lifeCard()
    }
}

// MARK: - A list

/// One list: its first open things, a tick each, and a line to add one. Ticking and adding
/// happen at once, with «تراجع» on the bar.
private struct ListCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store: ItemsStore
    let kind: BlockKind
    @Binding var route: LifeRoute?
    @State private var draft = ""
    @State private var ticking: Set<String> = []
    @FocusState private var typing: Bool

    private static let shown = 3

    init(kind: BlockKind, route: Binding<LifeRoute?>) {
        self.kind = kind
        _route = route
        _store = StateObject(wrappedValue: ItemsStore(list: kind.name))
    }

    /// Open ones; for habits, today's not kept yet.
    private var open: [ListItem] {
        store.isHabits ? store.today.filter { store.checkedToday[$0.id] == nil } : store.items
    }

    private var color: Color { Theme.Kinds.color(kind.name) }
    private var title: String { kind.label(lang.lang) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            CardHeader(title: title, symbol: kind.icon, color: color, count: open.count) {
                route = .list(kind)
            }
            ForEach(open.prefix(Self.shown)) { item in row(item) }
            if open.count > Self.shown {
                Button { route = .list(kind) } label: {
                    Text(String(format: lang.s("life.more"), AppLocale.number(open.count - Self.shown)))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
            } else if open.isEmpty && !store.loading {
                Text(lang.s("life.nothingOpen"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            addLine
        }
        .lifeCard()
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced, value: open.map(\.id))
        .loadedWhenShown { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
    }

    private func row(_ item: ListItem) -> some View {
        let struck = ticking.contains(item.id)
        return HStack(spacing: Theme.Spacing.xs) {
            TickCircle(checked: false, color: color,
                       ticking: Binding(get: { ticking.contains(item.id) },
                                        set: { if $0 { ticking.insert(item.id) } else { ticking.remove(item.id) } })) {
                store.toggle(api: state.api, item)
            }
            Text(item.text)
                .font(Theme.Typography.body)
                .foregroundColor(struck ? Theme.Colors.tertiaryText : Theme.Colors.primaryText)
                .strikethrough(struck, color: Theme.Colors.tertiaryText)
                .lineLimit(2)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
                .onTapGesture { route = .list(kind) }
        }
        .transition(.asymmetric(insertion: .opacity, removal: .move(edge: .leading).combined(with: .opacity)))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(item.text)
        .accessibilityValue(lang.s("a11y.notDone"))
        .accessibilityAction(named: lang.s("a11y.markDone")) { store.toggle(api: state.api, item) }
        .accessibilityAction { route = .list(kind) }
    }

    private var addLine: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Image(systemName: "plus")
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.tertiaryText)
                .frame(minWidth: 44, minHeight: 44)
                .accessibilityHidden(true)
            TextField(String(format: lang.s("life.addTo"), title), text: $draft)
                .font(Theme.Typography.body)
                .focused($typing)
                .submitLabel(.done)
                .onSubmit(add)
            if !draft.trimmingCharacters(in: .whitespaces).isEmpty {
                Button(action: add) {
                    Image(systemName: "arrow.up.circle.fill")
                        .scaledFont(Theme.Icon.lg)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("a11y.add"))
                .transition(.scale.combined(with: .opacity))
            }
        }
        .animation(Animation.spring(response: 0.3).reduced, value: draft.isEmpty)
    }

    private func add() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        Haptics.play(.selection)
        Task { await store.addWithUndo(api: state.api, text: text) }
    }
}

// MARK: - Reminders and messages to the future

private struct PlacesCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Binding var route: LifeRoute?

    var body: some View {
        VStack(spacing: 0) {
            CardHeader(title: lang.s("blocks.reminders"), symbol: "bell.fill", color: Theme.Kinds.reminders) {
                route = .reminders
            }
            Divider().overlay(Theme.Colors.hairline)
            CardHeader(title: lang.s("blocks.future"), symbol: "envelope.fill", color: Theme.Kinds.quiet) {
                route = .future
            }
        }
        .lifeCard()
    }
}

// MARK: - People

/// The people he talks about, as their initials.
private struct PeopleCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = PeopleStore()
    @Binding var route: LifeRoute?

    private static let shown = 6

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            CardHeader(title: lang.s("life.people"), symbol: "person.fill", color: Theme.Kinds.people,
                       count: store.people.count) { route = .people }
            if store.people.isEmpty {
                if !store.loading {
                    Text(lang.s("life.noPeople"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
            } else {
                Button { route = .people } label: {
                    HStack(spacing: Theme.Spacing.sm) {
                        ForEach(store.people.prefix(Self.shown)) { person in
                            Initials(name: person.name)
                        }
                        if store.people.count > Self.shown {
                            Text(String(format: lang.s("life.more"),
                                        AppLocale.number(store.people.count - Self.shown)))
                                .font(Theme.Typography.caption)
                                .foregroundColor(Theme.Colors.secondaryText)
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(store.people.prefix(Self.shown).map(\.name)
                    .joined(separator: lang.s("common.listSeparator")))
                .accessibilityAddTraits(.isButton)
            }
        }
        .lifeCard()
        .loadedWhenShown { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
    }
}

/// A name's initials in a circle: one letter for an Arabic name (two would join into a word).
struct Initials: View {
    let name: String
    @Environment(\.dynamicTypeSize) private var typeSize

    static func of(_ name: String) -> String {
        let words = name.split(whereSeparator: \.isWhitespace)
        guard let first = words.first?.first else { return "" }
        let arabic = first.unicodeScalars.first.map { (0x0600...0x06FF).contains($0.value) } ?? false
        if arabic || words.count < 2 { return String(first) }
        return String(first) + (words[1].first.map(String.init) ?? "")
    }

    var body: some View {
        let side: CGFloat = typeSize.isAccessibilitySize ? 52 : 40
        Text(Self.of(name).uppercased())
            .scaledFont(15, weight: .semibold, design: .rounded)
            .foregroundColor(Theme.Kinds.people)
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .frame(width: side, height: side)
            .background(Circle().fill(Theme.Kinds.people.opacity(0.16)))
    }
}

// MARK: - Tables and pages

/// His tables and pages, by name: a tap opens that one.
private struct PagesCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var tables = TablesStore()
    @StateObject private var boards = BoardsStore()
    @Binding var route: LifeRoute?

    private struct Name: Identifiable {
        let id: String
        let title: String
        let symbol: String
        let route: LifeRoute
    }

    private var names: [Name] {
        (state.showsTables ? tables.tables.map { Name(id: "t:" + $0.id, title: $0.name, symbol: "tablecells",
                                                       route: .table($0.id)) } : [])
        + (state.showsBoards ? boards.boards.map { Name(id: "b:" + $0.id, title: $0.title,
                                                         symbol: $0.icon ?? "rectangle.grid.1x2",
                                                         route: .board($0.id)) } : [])
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            CardHeader(title: lang.s("life.tablesPages"), symbol: "tablecells", color: Theme.Kinds.money,
                       count: names.count) { route = .tables }
            if names.isEmpty {
                if !tables.loading && !boards.loading {
                    Text(lang.s("life.noPages"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
            } else {
                ChipWrap(spacing: Theme.Spacing.sm) {
                    ForEach(names) { name in
                        Button { route = name.route } label: {
                            Label(name.title, systemImage: name.symbol)
                                .font(Theme.Typography.subheadline)
                                .foregroundColor(Theme.Colors.primaryText)
                                .lineLimit(1)
                                .padding(.horizontal, Theme.Spacing.md)
                                .frame(minHeight: 44)
                                .background(Capsule().fill(Theme.Colors.surface.opacity(0.7)))
                        }
                        .buttonStyle(PressScale())
                    }
                }
            }
        }
        .lifeCard()
        .loadedWhenShown { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in Task { await load() } }
        .onReceive(NotificationCenter.default.publisher(for: .sandyTablesChanged)) { _ in Task { await load() } }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBoardsChanged)) { _ in Task { await load() } }
    }

    private func load() async {
        async let t: Void = state.showsTables ? tables.load(api: state.api) : ()
        async let b: Void = state.showsBoards ? boards.load(api: state.api) : ()
        _ = await (t, b)
    }
}

// MARK: - Photos

/// His album (moved here from Profile, 14 Dec): its albums by name with how many in each, all
/// opening the album.
private struct PhotosCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Binding var route: LifeRoute?
    @State private var albums: [PhotoAlbum] = []
    @State private var loaded = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            CardHeader(title: lang.s("sandy.photos"), symbol: "photo.on.rectangle", color: Theme.Kinds.quiet,
                       count: nil) { route = .photos }
            if albums.isEmpty {
                if loaded {
                    Text(lang.s("life.noPhotos"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
            } else {
                ChipWrap(spacing: Theme.Spacing.sm) {
                    ForEach(albums, id: \.name) { album in
                        Button { route = .photos } label: {
                            HStack(spacing: Theme.Spacing.xs) {
                                Text(album.name)
                                    .foregroundColor(Theme.Colors.primaryText)
                                Text(AppLocale.number(album.count))
                                    .foregroundColor(Theme.Colors.tertiaryText)
                            }
                            .font(Theme.Typography.subheadline)
                            .lineLimit(1)
                            .padding(.horizontal, Theme.Spacing.md)
                            .frame(minHeight: 44)
                            .background(Capsule().fill(Theme.Colors.surface.opacity(0.7)))
                        }
                        .buttonStyle(PressScale())
                    }
                }
            }
        }
        .lifeCard()
        .loadedWhenShown {
            albums = (try? await state.api.photosAlbums()) ?? albums
            loaded = true
        }
    }
}

/// Loads as the card shows; one scrolled away and back within the half minute keeps what it has.
private struct LoadedWhenShown: ViewModifier {
    let load: () async -> Void
    @State private var at = Date.distantPast

    func body(content: Content) -> some View {
        content.task {
            guard Date().timeIntervalSince(at) > 30 else { return }
            await load()
            if !Task.isCancelled { at = Date() }
        }
    }
}

private extension View {
    func loadedWhenShown(_ load: @escaping () async -> Void) -> some View {
        modifier(LoadedWhenShown(load: load))
    }
}
