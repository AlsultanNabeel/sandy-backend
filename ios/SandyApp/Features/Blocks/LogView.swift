import SwiftUI

// MARK: - The log (My life)

struct LogView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var phase
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var store: LogStore
    /// The My Life tab: the cards and search above the log.
    private let isLife: Bool

    init(kind: String? = nil, isLife: Bool = false) {
        _store = StateObject(wrappedValue: LogStore(kind: kind))
        self.isLife = isLife
    }
    @State private var adding = false
    @State private var editing: LogEntry?
    @State private var summary: String?
    @State private var summarizing = false
    @State private var bringing = false
    @State private var search = ""
    @ObservedObject private var lifeStats = LifeStatsStore.shared
    @State private var spending: SpendingOpen?
    @State private var route: LifeRoute?
    /// My Life's search also looks in lists, reminders, people and tables.
    @StateObject private var lifeSearch = LifeSearchStore()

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
        if isLife { return lang.s("life.title") }
        return store.kind.map { kinds.kindOrBare($0, .log).label(lang.lang) } ?? lang.s("life.title")
    }

    var body: some View {
        List {
            if isLife {
                if query.isEmpty {
                    // The built-in page `life`: whatever he put above his cards (`LifePageCanvas`).
                    LifePageCanvas().blockRow()
                    LifeCards(stats: lifeStats.stats, projects: lifeStats.projects,
                              route: $route) { spending = SpendingOpen() }
                    Text(lang.s("life.log"))
                        .scaledFont(13, weight: .semibold)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .padding(.top, Theme.Spacing.md)
                        .accessibilityAddTraits(.isHeader)
                        .blockRow()
                } else {
                    LifeSearchResults(found: lifeSearch.found).blockRow()
                }
                filters.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
            BlockNotices(store: store).blockRow()
            if shown.isEmpty && store.loading && !store.hasSnapshot {
                SkeletonList().blockRow()
            } else if shown.isEmpty && !store.loading {
                LivelyEmptyState(line: lang.s("blocks.emptyLog")).blockRow()
            }
            ForEach(LogLine.lines(of: shown)) { line in
                // One view a line, always: with a title or a day's rows behind an `if` or a loop
                // of their own, the list counted every line again for each row it brought up.
                VStack(alignment: .leading, spacing: 0) {
                    switch line {
                    case .day(let day): dayTitle(day)
                    case .entry(let entry): row(entry)
                    }
                }
                .blockRow()
                .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                    if case .entry(let entry) = line {
                        Button(role: .destructive) { store.delete(api: state.api, entry) } label: {
                            Label(lang.s("blocks.delete"), systemImage: "trash")
                        }
                    }
                }
            }
            if store.hasOlder, query.isEmpty { olderButton.blockRow() }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        // Always shown: a search field that slides in on the same pull as the refresh
        // made the list jump.
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s(isLife ? "life.search" : "blocks.search"))
        .bubble(item: $spending) { _, close in SpendingCard(dismiss: close) }
        .navigationDestination(item: $route) { $0.destination }
        .navigationTitle(title)
        .toolbar {
            ToolbarItem(placement: .navigationBarLeading) { summaryMenu }
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus.circle.fill") }
            }
        }
        .task {
            await kinds.load(api: state.api)
            await store.load(api: state.api)
            if isLife { await lifeStats.load(api: state.api, withProjects: true) }
        }
        .pullToRefresh {
            async let rows: Void = store.load(api: state.api)
            async let numbers: Void = isLife ? lifeStats.load(api: state.api, withProjects: true) : ()
            _ = await (rows, numbers)
        }
        .refreshOnReturn {
            // Not over the older pages he brought: a load keeps only the newest.
            if store.entries.count <= LogStore.page { await store.load(api: state.api) }
        }
        .onChange(of: store.kind) { Task { await store.load(api: state.api) } }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            lifeSearch.forget()
            Task { await store.load(api: state.api) }
        }
        // Back in the front: what was added elsewhere meanwhile shows.
        .onChange(of: phase) { _, now in
            if now == .active { Task { await store.load(api: state.api) } }
        }
        .task(id: "\(query)|\(store.kind ?? "")") { await lookUp() }
        .task(id: isLife ? query : "") {
            guard isLife else { return }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            await lifeSearch.search(api: state.api, query, lists: kinds.lists.map(\.name))
        }
        .sheet(isPresented: $adding) {
            BlockAddSheet {
                BlockDetailCard(subject: .entry(LogEntry.blank(kind: store.kind ?? "note")), title: title,
                                isNew: true, logKinds: kinds.logKinds,
                                save: { new in
                                    Task { _ = await store.add(api: state.api, kind: new.kind, text: new.trimmed,
                                                               amount: new.expenseAmount, currency: new.expenseCurrency,
                                                               category: new.expenseCategory, at: new.time) }
                                }, dismiss: { adding = false })
            }
            .environmentObject(lang)
        }
        .bubble(item: $editing) { entry, close in
            BlockDetailCard(subject: .entry(entry), title: kinds.kindOrBare(entry.kind, .log).label(lang.lang),
                            save: { new in
                                store.update(api: state.api, entry, text: new.trimmed, amount: new.expenseAmount,
                                             category: new.expenseCategory, at: new.time ?? Date())
                            },
                            delete: { store.delete(api: state.api, entry) }, dismiss: close)
        }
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
        return Text(text)
            .font(Theme.Typography.subheadline.weight(.semibold))
            .foregroundColor(Theme.Colors.secondaryText)
            .padding(.top, Theme.Spacing.sm)
            .accessibilityAddTraits(.isHeader)
    }

    private var filters: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                chip(nil, title: lang.s("blocks.all"), icon: "square.grid.2x2")
                ForEach(kinds.logKinds) { k in chip(k.name, title: k.label(lang.lang), icon: k.icon) }
            }
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
        }
    }

    private func chip(_ name: String?, title: String, icon: String) -> some View {
        let on = store.kind == name
        return Button { store.kind = name } label: {
            Label(title, systemImage: icon)
                .font(Theme.Typography.caption)
                .padding(.horizontal, Theme.Spacing.md)
                .padding(.vertical, Theme.Spacing.sm)
                .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface.opacity(0.6)))
        }
        .buttonStyle(.plain)
    }

    private var olderButton: some View {
        Button {
            bringing = true
            Task {
                await store.loadOlder(api: state.api)
                bringing = false
            }
        } label: {
            Group { if bringing { LoadingDots() } else { Text(lang.s("blocks.older")) } }
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.accent)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.plain)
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
                Label(lang.s("blocks.summarize"), systemImage: "sparkles")
                    .labelStyle(.titleAndIcon)
                    .font(Theme.Typography.callout)
            }
        }
        .disabled(summarizing)
    }

    private func summarize(_ period: String) {
        summarizing = true
        Task {
            summary = (try? await state.api.summary(period: period)) ?? lang.s("blocks.errorLoad")
            summarizing = false
        }
    }

    /// The amount; with its currency's name when that is not his own, or its value is not known yet.
    private func money(_ entry: LogEntry) -> String? {
        if let amount = entry.amount {
            guard let code = entry.currency, !entry.isIn(lifeStats.stats.currency) else {
                return AppLocale.number(amount)
            }
            return CurrencyRow.said(amount, code)
        }
        return entry.paid.map { CurrencyRow.said($0.amount, $0.currency) }
    }

    private func row(_ entry: LogEntry) -> some View {
        let k = kinds.kind(entry.kind, .log)
        return HStack(alignment: .top, spacing: Theme.Spacing.md) {
            KindIcon(symbol: entry.kind == "expense" ? ExpenseCategory.icon(entry.category) : k?.icon ?? "circle",
                     color: Theme.Kinds.color(entry.kind))
            VStack(alignment: .leading, spacing: 2) {
                Text(entry.text).font(Theme.Typography.body).foregroundColor(Theme.Colors.primaryText)
                HStack(spacing: Theme.Spacing.sm) {
                    if let k { Text(k.label(lang.lang)) }
                    if let at = NotificationManager.parseISO(entry.at ?? "") {
                        Text(at.formatted(Date.FormatStyle(date: .omitted, time: .shortened)
                            .locale(AppLocale.current)))
                    }
                }
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            }
            Spacer(minLength: 0)
            if let money = money(entry) {
                Text(money)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.success)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture { editing = entry }
        .blockCard()
        .rowAccessibility(label: [k?.label(lang.lang) ?? "", entry.text,
                                  money(entry) ?? "",
                                  BlockDate.text(entry.at) ?? ""]
                                    .filter { !$0.isEmpty }.joined(separator: lang.s("common.listSeparator")),
                          hint: lang.s("a11y.rowHint"), open: { editing = entry },
                          actions: [(lang.s("a11y.delete"), { store.delete(api: state.api, entry) })])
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

/// A summary Sandy wrote, as a card with her face on it.
private struct SummarySheet: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                HStack(spacing: Theme.Spacing.sm) {
                    SandyAvatar(size: 36, mood: .happy)
                    Text(lang.s("blocks.summaryTitle"))
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.secondaryText)
                    Spacer()
                    ShareLink(item: text) { Image(systemName: "square.and.arrow.up") }
                        .foregroundColor(Theme.Colors.accent)
                }
                Text(text)
                    .scaledFont(17, design: .rounded)
                    .lineSpacing(6)
                    .foregroundColor(Theme.Colors.primaryText)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }
}

/// «🔥 سلسلة ٥ أيام · ١٢ يوم التزام»: days on which every habit due was kept.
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
            Label(lang.n("blocks.habitStreak", streak), systemImage: "flame.fill")
                .foregroundColor(streak > 0 ? Theme.Colors.warn : Theme.Colors.tertiaryText)
            Text("·").foregroundColor(Theme.Colors.tertiaryText)
            Text(lang.n("blocks.habitCommitted", committed))
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .font(Theme.Typography.caption.weight(.semibold))
        .contentTransition(.numericText())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("a11y.habitProgress"),
                                   lang.n("blocks.habitStreak", streak), AppLocale.number(committed)))
    }
}
