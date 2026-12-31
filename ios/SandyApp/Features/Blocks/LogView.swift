import SwiftUI

// MARK: - The log (My life)

/// What happened, newest first, a card for each day: all of it, or one kind (expenses, what she knows
/// of him). The field searches the whole of it on the server.
struct LogView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var store: LogStore
    /// Opened for one kind; without one, the kinds are to pick from over the days.
    private let only: String?

    init(kind: String? = nil, search: String = "") {
        _store = StateObject(wrappedValue: LogStore(kind: kind))
        _search = State(initialValue: search)
        only = kind
    }

    @State private var adding = false
    @State private var editing: LogEntry?
    @State private var summary: String?
    @State private var summarizing = false
    @State private var bringing = false
    @State private var search: String

    private var query: String { search.trimmingCharacters(in: .whitespaces) }

    private var shown: [LogEntry] {
        // The server's hits for the search; offline, the phone's rows filtered.
        if let found = store.found {
            // The phone's copy of a row wins: an edit made since shows at once.
            return found.compactMap { hit in store.entries.first { $0.id == hit.id } ?? hit }
        }
        return query.isEmpty ? store.entries
                             : store.entries.filter { $0.text.localizedCaseInsensitiveContains(query) }
    }

    /// Asks the server for the search, a moment after typing stops.
    private func lookUp() async {
        guard !query.isEmpty else { store.found = nil; return }
        try? await Task.sleep(for: .milliseconds(350))
        guard !Task.isCancelled else { return }
        store.found = try? await state.api.entries(kind: store.kind, limit: 200, q: query)
    }

    private var title: String {
        store.kind.map { kinds.kindOrBare($0, .log).label(lang.lang) } ?? lang.s("life.log")
    }

    var body: some View {
        SandyList {
            if only == nil { filters.listRowInsets(EdgeInsets()) }
            BlockNotices(store: store)
            if shown.isEmpty && store.loading && !store.hasSnapshot {
                SkeletonList()
            } else if shown.isEmpty && !store.loading {
                EmptyStage(line: lang.s("blocks.emptyLog"))
            }
            ForEach(LogLine.placed(LogLine.lines(of: shown))) { placed in
                // One view a line, always: with a title or a day's rows behind an `if` or a loop
                // of their own, the list counted every line again for each row it brought up.
                VStack(alignment: .leading, spacing: 0) {
                    switch placed.line {
                    case .day(let day): dayTitle(day)
                    case .entry(let entry): LogEntryRow(entry: entry, store: store) { editing = entry }
                    }
                }
                .cardRow(first: placed.first, last: placed.last, inCard: placed.isEntry)
                .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                    if case .entry(let entry) = placed.line {
                        Button(role: .destructive) { store.delete(api: state.api, entry) } label: {
                            Label(lang.s("blocks.delete"), systemImage: "trash")
                        }
                        .tint(Theme.Colors.deep)
                    }
                }
            }
            if store.hasOlder, query.isEmpty { olderButton }
        }
        // Always shown: a search field that slides in on the same pull as the refresh
        // made the list jump.
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s("blocks.search"))
        .navigationTitle(title)
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) { summaryMenu }
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("a11y.add"))
            }
        }
        .task {
            await kinds.load(api: state.api)
            await store.load(api: state.api)
        }
        .pullToRefresh { await store.load(api: state.api) }
        .refreshOnReturn {
            // Not over the older pages he brought: a load keeps only the newest.
            if store.entries.count <= LogStore.page { await store.load(api: state.api) }
        }
        .onChange(of: store.kind) { Task { await store.load(api: state.api) } }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        .task(id: "\(query)|\(store.kind ?? "")") { await lookUp() }
        .sheet(isPresented: $adding) { LogAddSheet(store: store, title: title) }
        .logEntryCard($editing, store: store)
        .sheet(item: Binding(get: { summary.map(SummaryText.init) }, set: { summary = $0?.text })) { s in
            SummarySheet(text: s.text).environmentObject(lang)
        }
    }

    /// «اليوم», «مبارح», or the day's date (with the year when it is not this one).
    private func dayTitle(_ day: Date) -> some View {
        let cal = Calendar.current
        let text: String
        if cal.isDateInToday(day) {
            text = lang.s("blocks.detail.today")
        } else if cal.isDateInYesterday(day) {
            text = lang.s("blocks.detail.yesterday")
        } else {
            var style = Date.FormatStyle().weekday(.wide).day().month(.wide).locale(AppLocale.current)
            if !cal.isDate(day, equalTo: Date(), toGranularity: .year) { style = style.year() }
            text = day.formatted(style)
        }
        return GroupHead(title: text).padding(.top, Theme.Spacing.lg)
    }

    private var filters: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                chip(nil, title: lang.s("blocks.all"), icon: "square.grid.2x2")
                ForEach(kinds.logKinds) { k in chip(k.name, title: k.label(lang.lang), icon: k.icon) }
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.sm)
        }
    }

    private func chip(_ name: String?, title: String, icon: String) -> some View {
        let on = store.kind == name
        return Button { store.kind = name } label: {
            Label(title, systemImage: icon).chip(on)
        }
        .buttonStyle(PressScale())
    }

    private var olderButton: some View {
        Button {
            bringing = true
            Task {
                await store.loadOlder(api: state.api)
                bringing = false
            }
        } label: {
            if bringing { LoadingDots() } else { Text(lang.s("blocks.older")) }
        }
        .buttonStyle(.sandyLink)
        .disabled(bringing)
    }

    private var summaryMenu: some View {
        Menu {
            ForEach(["today", "yesterday", "week", "last_week", "month", "last_month", "year"], id: \.self) { period in
                Button(lang.s("blocks.period." + period)) { summarize(period) }
            }
        } label: {
            if summarizing {
                LoadingDots()
            } else {
                Image(systemName: "sparkles").cornerButton()
            }
        }
        .disabled(summarizing)
        .accessibilityLabel(lang.s("blocks.summarize"))
    }

    private func summarize(_ period: String) {
        summarizing = true
        Task {
            summary = (try? await state.api.summary(period: period)) ?? lang.s("blocks.errorLoad")
            summarizing = false
        }
    }
}

/// One thing that happened: what, of what kind and when, and how much it cost. A tap opens it.
struct LogEntryRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    let entry: LogEntry
    /// Its kind is said under it, where kinds stand together.
    var showsKind = true
    let store: LogStore
    let open: () -> Void

    static func icon(_ entry: LogEntry) -> String {
        entry.kind == "expense" ? ExpenseCategory.icon(entry.category)
            : KindsStore.shared.kind(entry.kind, .log)?.icon ?? "circle"
    }

    /// The amount with its currency's name, his own too: «7 دولار» in the words beside a bare 377
    /// reads as dollars. What he paid, when its value is not known yet.
    static func money(_ entry: LogEntry, mine: String?) -> String? {
        if let amount = entry.amount {
            let code = entry.currency ?? mine ?? ""
            return code.isEmpty ? AppLocale.number(amount) : CurrencyRow.said(amount, code)
        }
        return entry.paid.map { CurrencyRow.said($0.amount, $0.currency) }
    }

    var body: some View {
        let kind = KindsStore.shared.kind(entry.kind, .log)?.label(lang.lang)
        let money = Self.money(entry, mine: life.stats.currency)
        let time = NotificationManager.parseISO(entry.at ?? "").map(DayRow.time)
        SandyRow(icon: Self.icon(entry), title: entry.text,
                 detail: showsKind ? [kind, time].compactMap { $0 }.joined(separator: " · ")
                                   : BlockDate.text(entry.at), value: money)
            .onTapGesture(perform: open)
            .rowAccessibility(label: [kind ?? "", entry.text, money ?? "", BlockDate.text(entry.at) ?? ""]
                                .filter { !$0.isEmpty }.joined(separator: lang.s("common.listSeparator")),
                              hint: lang.s("a11y.rowHint"), open: open,
                              actions: [(lang.s("a11y.delete"), { store.delete(api: state.api, entry) })])
    }
}

extension View {
    /// The card of one thing that happened: changed or deleted there.
    func logEntryCard(_ item: Binding<LogEntry?>, store: LogStore) -> some View {
        modifier(LogEntryCard(entry: item, store: store))
    }
}

private struct LogEntryCard: ViewModifier {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Binding var entry: LogEntry?
    let store: LogStore

    func body(content: Content) -> some View {
        content.smallSheet(item: $entry) { entry, close in
            BlockDetailCard(subject: .entry(entry),
                            title: KindsStore.shared.kindOrBare(entry.kind, .log).label(lang.lang),
                            save: { new in
                                store.update(api: state.api, entry, text: new.trimmed, amount: new.expenseAmount,
                                             category: new.expenseCategory, at: new.time ?? Date())
                            },
                            delete: { store.delete(api: state.api, entry) }, dismiss: close)
        }
    }
}

/// Something that happened, written by hand: what, how much, and when.
struct LogAddSheet: View {
    @EnvironmentObject var state: AppState
    @Environment(\.dismiss) private var dismiss
    let store: LogStore
    let title: String

    var body: some View {
        BlockAddSheet {
            BlockDetailCard(subject: .entry(LogEntry.blank(kind: store.kind ?? "note")), title: title,
                            isNew: true, logKinds: KindsStore.shared.logKinds,
                            save: { new in
                                Task { _ = await store.add(api: state.api, kind: new.kind, text: new.trimmed,
                                                           amount: new.expenseAmount, currency: new.expenseCurrency,
                                                           category: new.expenseCategory, at: new.time) }
                            }, dismiss: { dismiss() })
        }
    }
}

/// One line of the log on screen: a day's title, or a row under it.
enum LogLine: Identifiable, Equatable {
    case day(Date)
    case entry(LogEntry)

    var id: String {
        switch self {
        case .day(let day): return "day:\(day.timeIntervalSince1970)"
        case .entry(let entry): return entry.id
        }
    }

    /// A line and where it stands in its day's card.
    struct Placed: Identifiable {
        let line: LogLine
        let first: Bool
        let last: Bool

        var id: String { line.id }
        var isEntry: Bool { if case .entry = line { return true } else { return false } }
    }

    static func placed(_ lines: [LogLine]) -> [Placed] {
        func opensDay(_ i: Int) -> Bool {
            guard lines.indices.contains(i) else { return true }
            if case .day = lines[i] { return true } else { return false }
        }
        return lines.enumerated().map { i, line in
            Placed(line: line, first: opensDay(i - 1), last: opensDay(i + 1))
        }
    }

    /// The rows as they come (newest first), a title where the day changes; a row with no time
    /// goes under none.
    static func lines(of entries: [LogEntry], calendar: Calendar = .current) -> [LogLine] {
        var out: [LogLine] = []
        var under: Date?
        for entry in entries {
            let day = NotificationManager.parseISO(entry.at ?? "").map { calendar.startOfDay(for: $0) }
            if let day, day != under { out.append(.day(day)) }
            under = day
            out.append(.entry(entry))
        }
        return out
    }
}

private struct SummaryText: Identifiable {
    let text: String
    var id: String { text }
}

/// A summary Sandy wrote.
private struct SummarySheet: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String

    var body: some View {
        SandySheet(title: lang.s("blocks.summaryTitle")) {
            Text(text)
                .lineSpacing(6)
                .foregroundColor(Theme.Colors.text)
                .textSelection(.enabled)
            ShareLink(item: text) { Label(lang.s("chat.share"), systemImage: "square.and.arrow.up") }
                .buttonStyle(.sandySecond)
        }
    }
}

/// «سلسلة ٥ أيام · ١٢ يوم التزام»: days on which every habit due was kept.
struct HabitProgressLine: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var habits: ItemsStore
    @ObservedObject private var stats = LifeStatsStore.shared

    var body: some View {
        let progress = stats.stats.habitProgress ?? HabitProgress(baseCommitted: 0, baseStreak: 0)
        let done = habits.todayComplete
        let streak = progress.streak(todayComplete: done)
        let committed = progress.committed(todayComplete: done)
        HStack(spacing: Theme.Spacing.sm) {
            Label(lang.n("blocks.habitStreak", streak), systemImage: "flame")
                .foregroundColor(streak > 0 ? Theme.Colors.ice : Theme.Colors.quiet)
            Text("·").foregroundColor(Theme.Colors.quiet)
            Text(lang.n("blocks.habitCommitted", committed))
                .foregroundColor(Theme.Colors.quiet)
        }
        .font(Theme.Typography.quiet)
        .contentTransition(.numericText())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("a11y.habitProgress"),
                                   lang.n("blocks.habitStreak", streak), AppLocale.number(committed)))
    }
}
