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
                Section {
                    LabeledContent(lang.s("developer.total"), value: TraceFormat.usd(c.totalUsd))
                        .font(Theme.Typography.strong)
                    Text(lang.n("developer.lastDays", c.days))
                        .font(Theme.Typography.quiet)
                        .foregroundColor(Theme.Colors.quiet)
                }
                SandySection(lang.s("developer.byUser")) {
                    ForEach(c.byUser, id: \.self) { user in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text(user.label.isEmpty ? user.userId : user.label)
                                    .font(Theme.Typography.strong).lineLimit(1)
                                Spacer()
                                Text(TraceFormat.usd(user.usd))
                            }
                            Text(turns(user.turns) + " · " + TraceFormat.tokens(user.tokensIn, user.tokensOut, lang))
                                .font(Theme.Typography.quiet)
                                .foregroundColor(Theme.Colors.quiet)
                        }
                    }
                }
                SandySection(lang.s("developer.bySource")) {
                    ForEach(c.bySource, id: \.self) { source in
                        LabeledContent(lang.s("developer.\(source.source)"),
                                       value: turns(source.turns) + " · " + TraceFormat.usd(source.usd))
                    }
                }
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
