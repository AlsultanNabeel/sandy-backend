// جلسة التركيز على شاشة القفل؛ يبدأها التطبيق (SandyApp/Widgets/FocusLiveActivity.swift).

import ActivityKit
import SwiftUI
import WidgetKit

private extension SandyFocusAttributes.ContentState {
    var icon: String { isBreak ? "cup.and.saucer" : "timer" }

    /// مضمون مرتّب حتى لو وصلت أرقام غريبة.
    var range: ClosedRange<Date> {
        phaseStartedAt <= phaseEndsAt ? phaseStartedAt...phaseEndsAt : phaseEndsAt...phaseEndsAt
    }

    func phaseTitle(arabic: Bool) -> String {
        if isBreak { return said(arabic, "استراحة", "Break") }
        return said(arabic, "تركيز", "Focus")
    }

    /// «الدورة ٢ من ٤» بأرقام لغة التطبيق.
    func cycleText(arabic: Bool) -> String {
        let f = NumberFormatter()
        f.locale = Locale(identifier: arabic ? "ar" : "en")
        let c = f.string(from: NSNumber(value: cycle)) ?? String(cycle)
        let n = f.string(from: NSNumber(value: cycles)) ?? String(cycles)
        return said(arabic, "الدورة %@ من %@", "Cycle %@ of %@", c, n)
    }
}

private extension SandyFocusAttributes {
    func title(_ state: ContentState) -> String {
        let t = label.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? state.phaseTitle(arabic: isArabic) : t
    }
}

private struct FocusCountdown: View {
    let state: SandyFocusAttributes.ContentState
    var body: some View {
        Text(timerInterval: state.range, countsDown: true)
            .monospacedDigit()
            .multilineTextAlignment(.center)
    }
}

/// يفتح `sandy://focus/stop`، والتطبيق بينهي الجلسة.
private struct StopFocusLink: View {
    let arabic: Bool
    var compact = false
    var body: some View {
        Link(destination: SandyFocusLinks.stop) {
            HStack(spacing: 6) {
                Image(systemName: "stop")
                if !compact {
                    Text(said(arabic, "إنهاء", "Stop")).font(Theme.Typography.label)
                }
            }
            .foregroundStyle(Theme.Colors.eye)
            .padding(.horizontal, compact ? 12 : 14)
            .frame(height: 36)
            .background(Capsule().fill(Theme.Colors.surface2))
        }
        .accessibilityLabel(said(arabic, "إنهاء جلسة التركيز", "Stop focus session"))
    }
}

private struct FocusGlyph: View {
    let state: SandyFocusAttributes.ContentState
    var size: CGFloat
    var body: some View {
        ZStack {
            Circle().fill(Theme.Colors.surface2)
            Image(systemName: state.icon)
                .font(.system(size: size * 0.46, weight: .semibold))
                .foregroundStyle(Theme.Colors.ice)
        }
        .frame(width: size, height: size)
    }
}

struct SandyFocusLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: SandyFocusAttributes.self) { context in
            let ar = context.attributes.isArabic
            let st = context.state
            VStack(spacing: 10) {
                HStack(spacing: 12) {
                    FocusGlyph(state: st, size: 44)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(context.attributes.title(st))
                            .font(Theme.Typography.strong)
                            .foregroundStyle(Theme.Colors.eye)
                            .lineLimit(1)
                        Text(st.phaseTitle(arabic: ar) + " · " + st.cycleText(arabic: ar))
                            .font(Theme.Typography.quiet)
                            .foregroundStyle(Theme.Colors.quiet)
                    }
                    Spacer(minLength: 0)
                    FocusCountdown(state: st)
                        .font(Theme.Typography.font(30, .bold, relativeTo: .title))
                        .foregroundStyle(Theme.Colors.eye)
                        .frame(maxWidth: 110)
                }
                HStack {
                    ProgressView(timerInterval: st.range, countsDown: true) {
                        EmptyView()
                    } currentValueLabel: {
                        EmptyView()
                    }
                    .tint(Theme.Colors.rim)
                    StopFocusLink(arabic: ar, compact: true)
                }
            }
            .padding(16)
            .environment(\.layoutDirection, ar ? .rightToLeft : .leftToRight)
            .environment(\.locale, Locale(identifier: ar ? "ar" : "en"))
            .activityBackgroundTint(Theme.Colors.surface1)
            .activitySystemActionForegroundColor(Theme.Colors.ice)
        } dynamicIsland: { context in
            let ar = context.attributes.isArabic
            let st = context.state
            let dir: LayoutDirection = ar ? .rightToLeft : .leftToRight
            let locale = Locale(identifier: ar ? "ar" : "en")
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 8) {
                        FocusGlyph(state: st, size: 32)
                        Text(st.phaseTitle(arabic: ar)).font(Theme.Typography.strong)
                    }
                    .environment(\.layoutDirection, dir)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    FocusCountdown(state: st)
                        .font(Theme.Typography.font(20, .bold, relativeTo: .title3))
                        .foregroundStyle(Theme.Colors.ice)
                        .frame(maxWidth: 90)
                        .environment(\.locale, locale)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(context.attributes.title(st))
                                .font(Theme.Typography.label)
                                .lineLimit(1)
                            Text(st.cycleText(arabic: ar))
                                .font(Theme.Typography.quiet)
                                .foregroundStyle(Theme.Colors.quiet)
                        }
                        Spacer(minLength: 0)
                        StopFocusLink(arabic: ar)
                    }
                    .padding(.top, 4)
                    .environment(\.layoutDirection, dir)
                    .environment(\.locale, locale)
                }
            } compactLeading: {
                Image(systemName: st.icon)
                    .foregroundStyle(Theme.Colors.ice)
            } compactTrailing: {
                FocusCountdown(state: st)
                    .font(Theme.Typography.font(12, .semibold, relativeTo: .caption2))
                    .foregroundStyle(Theme.Colors.ice)
                    .frame(maxWidth: 44)
                    .environment(\.locale, locale)
            } minimal: {
                ProgressView(timerInterval: st.range, countsDown: true) {
                    EmptyView()
                } currentValueLabel: {
                    Image(systemName: st.icon).font(.system(size: 9, weight: .bold))
                }
                .progressViewStyle(.circular)
                .tint(Theme.Colors.rim)
            }
            .widgetURL(URL(string: "sandy://focus"))
            .keylineTint(Theme.Colors.body)
        }
    }
}
