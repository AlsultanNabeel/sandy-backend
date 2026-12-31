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
                summary(usage)
                QuietNote(lang.s("usage.\(usage.state).note"))
                if !usage.by.isEmpty {
                    CardGroup(title: lang.s("usage.wentOn")) {
                        ForEach(usage.by, id: \.self) { part in
                            VStack(spacing: 0) {
                                SandyRow(icon: UsageFormat.icon(part.kind), title: lang.s("usage.kind.\(part.kind)"),
                                         value: UsageFormat.percent(part.share))
                                FillLine(share: part.share)
                                    .padding(.leading, SandyCardLine.icon + Theme.Spacing.gap)
                                    .padding(.bottom, Theme.Spacing.md)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                    .padding(.top, Theme.Spacing.lg)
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
                .font(Theme.Typography.heading)
                .foregroundColor(Theme.Colors.eye)
            if let share = usage.share {
                FillLine(share: share, warns: usage.state == "over").accessibilityHidden(true)
            }
            if usage.share != nil, let day = usage.renewsDate {
                QuietNote(String(format: lang.s("usage.renews"), UsageFormat.day(day)))
            }
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardSurface()
        .accessibilityElement(children: .combine)
    }
}
