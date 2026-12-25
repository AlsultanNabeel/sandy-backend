import SwiftUI

/// His month's allowance: how much of it is gone, when it starts again, and what it went on.
/// Shares only: what Sandy costs to run is the owner's to see in money (`AllowancesSection`).
struct UsageView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = UsageStore()

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if let usage = store.usage {
                Section { summary(usage) } footer: { Text(lang.s("usage.\(usage.state).note")) }
                if !usage.by.isEmpty {
                    Section(lang.s("usage.wentOn")) {
                        ForEach(usage.by, id: \.self) { part in
                            HStack {
                                Label(lang.s("usage.kind.\(part.kind)"), systemImage: UsageFormat.icon(part.kind))
                                Spacer()
                                Text(UsageFormat.percent(part.share))
                                    .foregroundColor(Theme.Colors.secondaryText)
                                    .monospacedDigit()
                            }
                            .font(Theme.Typography.body)
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
        }
        .overlay { if store.loading && store.usage == nil { ProgressView() } }
        .navigationTitle(lang.s("usage.title"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func summary(_ usage: Usage) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if let share = usage.share {
                Text(String(format: lang.s("usage.used"), UsageFormat.percent(share)))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                ProgressView(value: share)
                    .tint(UsageFormat.color(usage.state))
                    .accessibilityHidden(true)
            } else {
                Text(lang.s("usage.noLimit"))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
            }
            if usage.share != nil, let day = usage.renewsDate {
                Text(String(format: lang.s("usage.renews"), UsageFormat.day(day)))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
        }
        .padding(.vertical, Theme.Spacing.xs)
        .accessibilityElement(children: .combine)
    }
}
