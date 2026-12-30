import SwiftUI

/// This month's spending: the number, his limit, what went where, and every expense behind the last
/// row. «+» adds one, the limit is changed by tapping it.
struct SpendingPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    @StateObject private var log = LogStore(kind: "expense")
    @State private var adding = false
    @State private var limiting: Ask?

    private var stats: LifeStats { life.stats }
    private var limit: Double? { stats.budget.flatMap { $0 > 0 ? $0 : nil } }

    private var categories: [(String, Double)] {
        (stats.byCategory ?? [:]).filter { $0.value > 0 }.sorted { $0.value > $1.value }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                    Text(lang.s("life.stat.spent")).foregroundColor(Theme.Colors.quiet)
                    if let limit { BudgetLine(share: stats.spent / limit) }
                    Button { limiting = Ask(id: "limit") } label: {
                        SandyRow(icon: "gauge.with.needle", title: lang.s("life.budget.limit"),
                                 value: limit.map { AppLocale.number(Int($0.rounded())) } ?? lang.s("life.budget.none"))
                    }
                    .buttonStyle(PressScale())
                }
                SandyGroup(title: lang.s("life.budget.where")) {
                    if categories.isEmpty { QuietNote(lang.s("life.budget.empty")) }
                    ForEach(categories, id: \.0) { name, amount in
                        VStack(spacing: Theme.Spacing.xs) {
                            SandyRow(title: lang.s("blocks.cat." + name),
                                     value: AppLocale.number(Int(amount.rounded())))
                            FillLine(share: stats.spent > 0 ? amount / stats.spent : 0)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                NavigationLink { LogView(kind: "expense") } label: {
                    SandyRow(icon: "creditcard", title: lang.s("life.seeExpenses")) {
                        Image(systemName: "chevron.forward").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.quiet)
                    }
                }
                .buttonStyle(PressScale())
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(AppLocale.number(Int(stats.spent.rounded())))
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { adding = true } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("a11y.add"))
            }
        }
        .task { await life.load(api: state.api) }
        .pullToRefresh { await life.load(api: state.api) }
        .sheet(isPresented: $adding) { LogAddSheet(store: log, title: lang.s("life.seeExpenses")) }
        .smallSheet(item: $limiting) { _, close in LimitCard(limit: limit, close: close) }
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

/// The month against his limit, and a word in amber from the fifth before it.
struct BudgetLine: View {
    let share: Double

    var body: some View {
        VStack(spacing: Theme.Spacing.sm) {
            FillLine(share: share, warns: share >= 1)
            if share >= 0.8 {
                Text(LanguageManager.shared.s(share >= 1 ? "life.overLimit" : "life.nearLimit"))
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.warning)
            }
        }
    }
}
