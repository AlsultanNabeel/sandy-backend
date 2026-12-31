import SwiftUI

/// This month's spending: the number against his limit, what went where, and the latest of it, with
/// every expense behind «كله». «+» adds one, the limit is changed by tapping it.
struct SpendingPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    @StateObject private var log = LogStore(kind: "expense")
    @State private var adding = false
    @State private var limiting: Ask?
    @State private var editing: LogEntry?
    @State private var showsAll = false

    private var stats: LifeStats { life.stats }

    private var categories: [(String, Double)] {
        (stats.byCategory ?? [:]).filter { $0.value > 0 }.sorted { $0.value > $1.value }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                VStack(spacing: Theme.Spacing.gap) {
                    SpendingCard(stats: stats)
                    SandyCard {
                        Button { limiting = Ask(id: "limit") } label: {
                            SandyRow(icon: "gauge.with.needle", title: lang.s("life.budget.limit"),
                                     value: stats.limit.map { AppLocale.number(Int($0.rounded())) }
                                         ?? lang.s("life.budget.none"))
                        }
                    }
                    .buttonStyle(.row)
                }
                if !categories.isEmpty {
                    CardGroup(title: lang.s("life.budget.where")) {
                        ForEach(categories, id: \.0) { name, amount in
                            VStack(spacing: 0) {
                                SandyRow(icon: ExpenseCategory.icon(name), title: lang.s("blocks.cat." + name),
                                         value: AppLocale.number(Int(amount.rounded())))
                                FillLine(share: stats.spent > 0 ? amount / stats.spent : 0)
                                    .padding(.leading, SandyCardLine.icon + Theme.Spacing.gap)
                                    .padding(.bottom, Theme.Spacing.md)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                latest
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("layout.feature.expenses"))
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("a11y.add"))
            }
        }
        .navigationDestination(isPresented: $showsAll) { LogView(kind: "expense") }
        .task { await load() }
        .pullToRefresh { await load() }
        .refreshOnReturn { await load() }
        .sheet(isPresented: $adding) { LogAddSheet(store: log, title: lang.s("life.seeExpenses")) }
        .smallSheet(item: $limiting) { _, close in LimitCard(limit: stats.limit, close: close) }
        .logEntryCard($editing, store: log)
    }

    @ViewBuilder private var latest: some View {
        if log.entries.isEmpty {
            if log.loading { SkeletonList(rows: 3) } else { QuietNote(lang.s("life.budget.empty")) }
        } else {
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                GroupHead(title: lang.s("life.latest")) {
                    GroupMore(title: lang.s("today.all")) { showsAll = true }
                }
                SandyCard {
                    ForEach(log.entries.prefix(5)) { entry in
                        LogEntryRow(entry: entry, showsKind: false, store: log) { editing = entry }
                    }
                }
            }
        }
    }

    private func load() async {
        async let a: Void = life.load(api: state.api)
        async let b: Void = log.load(api: state.api)
        _ = await (a, b)
    }
}

/// The month's spending in a card: how much, of how much, the line between them, and a word in amber
/// from the fifth before his limit.
struct SpendingCard: View {
    @EnvironmentObject var lang: LanguageManager
    let stats: LifeStats
    var opens = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                Text(AppLocale.number(Int(stats.spent.rounded())))
                    .font(Theme.Typography.title)
                    .foregroundColor(Theme.Colors.eye)
                    .contentTransition(.numericText())
                Text(stats.limit.map { String(format: lang.s("life.ofBudget"), AppLocale.number(Int($0.rounded()))) }
                     ?? lang.s("life.stat.spent"))
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.quiet)
                Spacer(minLength: 0)
                if opens { RowArrow() }
            }
            if let limit = stats.limit {
                let share = stats.spent / limit
                FillLine(share: share, warns: share >= 1)
                if share >= 0.8 {
                    let left = AppLocale.number(Int((limit - stats.spent).rounded()))
                    Text(share >= 1 ? lang.s("life.overLimit") : String(format: lang.s("life.nearLimit"), left))
                        .font(Theme.Typography.quiet)
                        .foregroundColor(Theme.Colors.warning)
                }
            }
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardSurface()
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// His limit for a month, or none.
private struct LimitCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let limit: Double?
    let close: () -> Void
    @State private var typed = ""

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(lang.s("life.budget.limit"))
            TextField(lang.s("life.budget.none"), text: $typed)
                .keyboardType(.decimalPad)
                .sandyField()
            SheetActions(title: lang.s("blocks.save"), cancel: close) {
                LifeStatsStore.shared.setBudget(api: state.api, Digits.number(typed) ?? 0)
                Haptics.play(.success)
                close()
            }
        }
        .onAppear { if let limit { typed = String(Int(limit.rounded())) } }
    }
}
