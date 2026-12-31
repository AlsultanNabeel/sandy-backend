import SwiftUI

/// What was spent in the last thirty days: the total, by user, by source.
struct CostsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = OwnerStore()
    @StateObject private var allowances = AllowancesStore()

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            AllowancesSection(store: allowances)
            if let c = store.costs {
                SandyCard(icons: false) {
                    SandyRow(title: lang.s("developer.total"), detail: lang.n("developer.lastDays", c.days),
                             value: TraceFormat.usd(c.totalUsd))
                }
                CardGroup(title: lang.s("developer.byUser"), icons: false) {
                    ForEach(c.byUser, id: \.self) { user in
                        SandyRow(title: user.label.isEmpty ? user.userId : user.label,
                                 detail: turns(user.turns) + " · "
                                     + TraceFormat.tokens(user.tokensIn, user.tokensOut, lang),
                                 value: TraceFormat.usd(user.usd))
                    }
                }
                .padding(.top, Theme.Spacing.lg)
                CardGroup(title: lang.s("developer.bySource"), icons: false) {
                    ForEach(c.bySource, id: \.self) { source in
                        SandyRow(title: lang.s("developer.\(source.source)"), detail: turns(source.turns),
                                 value: TraceFormat.usd(source.usd))
                    }
                }
                .padding(.top, Theme.Spacing.lg)
            }
        }
        .overlay { if store.loading && store.costs == nil { LoadingDots() } }
        .navigationTitle(lang.s("developer.costs"))
        .task { await load() }
        .pullToRefresh { await load() }
    }

    private func load() async {
        async let limits: Void = allowances.load(api: state.api)
        await store.loadCosts(api: state.api)
        await limits
    }

    private func turns(_ n: Int) -> String {
        lang.n("developer.turns", n)
    }
}
