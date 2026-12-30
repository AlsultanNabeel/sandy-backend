import SwiftUI

/// His month's allowance: how much of it is gone, when it starts again, and what it went on.
/// Shares only: what Sandy costs to run is the owner's to see in money (`AllowancesSection`).
struct UsageView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = UsageStore()

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if let usage = store.usage {
                Section {
                    summary(usage)
                    QuietNote(lang.s("usage.\(usage.state).note"))
                }
                if !usage.by.isEmpty {
                    SandySection(lang.s("usage.wentOn")) {
                        ForEach(usage.by, id: \.self) { part in
                            VStack(spacing: Theme.Spacing.sm) {
                                SandyRow(icon: UsageFormat.icon(part.kind), title: lang.s("usage.kind.\(part.kind)"),
                                         value: UsageFormat.percent(part.share))
                                FillLine(share: part.share).accessibilityHidden(true)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
        }
        .overlay { if store.loading && store.usage == nil { LoadingDots() } }
        .navigationTitle(lang.s("usage.title"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func summary(_ usage: Usage) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(usage.share.map { String(format: lang.s("usage.used"), UsageFormat.percent($0)) }
                 ?? lang.s("usage.noLimit"))
                .font(Theme.Typography.answer)
                .foregroundColor(Theme.Colors.eye)
            if let share = usage.share {
                FillLine(share: share, warns: usage.state == "over").accessibilityHidden(true)
            }
            if usage.share != nil, let day = usage.renewsDate {
                QuietNote(String(format: lang.s("usage.renews"), UsageFormat.day(day)))
            }
        }
        .padding(.vertical, Theme.Spacing.xs)
        .accessibilityElement(children: .combine)
    }
}
