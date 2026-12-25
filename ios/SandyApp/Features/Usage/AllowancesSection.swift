import SwiftUI

/// On the owner's cost page: what each user cost this month against his limit, and changing it.
struct AllowancesSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: AllowancesStore

    /// The limits offered, in dollars a month.
    static let choices: [Double] = [2, 5, 10, 20, 50]

    var body: some View {
        if !store.notice.isEmpty {
            SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
        }
        if let all = store.allowances, !all.users.isEmpty {
            Section {
                ForEach(all.users) { row($0) }
            } header: {
                Text(lang.s("usage.owner.title"))
            } footer: {
                Text(lang.s("usage.owner.note"))
            }
        }
    }

    private func row(_ user: Allowances.User) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(user.label.isEmpty ? user.userId : user.label)
                    .font(Theme.Typography.headline).lineLimit(1)
                Text(TraceFormat.usd(user.usedUsd))
                    .font(Theme.Typography.caption)
                    .foregroundColor(user.state == "over" ? Theme.Colors.warn : Theme.Colors.secondaryText)
            }
            Spacer()
            Menu {
                ForEach(Self.choices, id: \.self) { usd in
                    Button(limit(usd)) { set(usd, for: user) }
                }
                Button(lang.s("usage.owner.none")) { set(0, for: user) }
                Button(lang.s("usage.owner.default")) { set(nil, for: user) }
            } label: {
                Text(user.limitUsd > 0 ? limit(user.limitUsd) : lang.s("usage.owner.none"))
                    .font(Theme.Typography.button)
                    .frame(minHeight: 44)
            }
            .disabled(store.saving)
            .accessibilityLabel(lang.s("usage.owner.change"))
        }
    }

    private func limit(_ usd: Double) -> String {
        String(format: lang.s("usage.owner.limit"), TraceFormat.usd(usd))
    }

    private func set(_ usd: Double?, for user: Allowances.User) {
        Task { await store.setLimit(usd, for: user.userId, api: state.api) }
    }
}
