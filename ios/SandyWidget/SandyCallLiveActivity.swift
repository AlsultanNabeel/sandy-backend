// مكالمة ساندي على شاشة القفل والجزيرة؛ يبدأها التطبيق (SandyApp/Widgets/CallLiveActivity.swift).

import ActivityKit
import SwiftUI
import WidgetKit

private extension SandyCallAttributes.Phase {
    func title(arabic: Bool) -> String {
        switch self {
        case .connecting: return said(arabic, "عم توصل…", "Connecting…")
        case .listening:  return said(arabic, "عم تسمع", "Listening")
        case .speaking:   return said(arabic, "عم تحكي", "Speaking")
        case .writing:    return said(arabic, "عم تسمع وتكتب", "Listening, taking notes")
        }
    }

    var icon: String {
        switch self {
        case .connecting: return "antenna.radiowaves.left.and.right"
        case .listening:  return "mic"
        case .speaking:   return "waveform"
        case .writing:    return "ear"
        }
    }
}

private struct CallTimer: View {
    let startedAt: Date
    var body: some View {
        Text(timerInterval: startedAt...startedAt.addingTimeInterval(6 * 3600), countsDown: false)
            .monospacedDigit()
    }
}

/// Opens `sandy://call/end`, which ends the call in the app.
private struct EndCallLink: View {
    let arabic: Bool
    var compact = false
    var body: some View {
        Link(destination: SandyLinks.endCall) {
            HStack(spacing: 6) {
                Image(systemName: "phone.down")
                if !compact {
                    Text(said(arabic, "إنهاء", "End")).font(Theme.Typography.label)
                }
            }
            .foregroundStyle(Theme.Colors.eye)
            .padding(.horizontal, compact ? 10 : 14)
            .frame(height: 36)
            .background(Capsule().fill(Theme.Colors.surface2))
        }
        .accessibilityLabel(said(arabic, "إنهاء المكالمة", "End call"))
    }
}

struct SandyCallLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: SandyCallAttributes.self) { context in
            let ar = context.attributes.isArabic
            HStack(spacing: 12) {
                SandyMark(width: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text(said(ar, "ساندي", "Sandy"))
                        .font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
                    Label(context.state.phase.title(arabic: ar),
                          systemImage: context.state.phase.icon)
                        .font(Theme.Typography.strong)
                        .foregroundStyle(Theme.Colors.eye)
                    CallTimer(startedAt: context.state.startedAt)
                        .font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
                }
                Spacer(minLength: 0)
                EndCallLink(arabic: ar, compact: true)
            }
            .padding(16)
            .environment(\.layoutDirection, ar ? .rightToLeft : .leftToRight)
            .environment(\.locale, Locale(identifier: ar ? "ar" : "en"))
            .activityBackgroundTint(Theme.Colors.surface1)
            .activitySystemActionForegroundColor(Theme.Colors.ice)
        } dynamicIsland: { context in
            let ar = context.attributes.isArabic
            let dir: LayoutDirection = ar ? .rightToLeft : .leftToRight
            let locale = Locale(identifier: ar ? "ar" : "en")
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 8) {
                        SandyMark(width: 32)
                        Text(said(ar, "ساندي", "Sandy")).font(Theme.Typography.strong)
                    }
                    .environment(\.layoutDirection, dir)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    CallTimer(startedAt: context.state.startedAt)
                        .font(Theme.Typography.strong)
                        .foregroundStyle(Theme.Colors.ice)
                        .frame(maxWidth: 80)
                        .environment(\.locale, locale)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack {
                        Label(context.state.phase.title(arabic: ar),
                              systemImage: context.state.phase.icon)
                            .font(Theme.Typography.label)
                        Spacer(minLength: 0)
                        EndCallLink(arabic: ar)
                    }
                    .padding(.top, 4)
                    .environment(\.layoutDirection, dir)
                }
            } compactLeading: {
                SandyMark(width: 22)
            } compactTrailing: {
                CallTimer(startedAt: context.state.startedAt)
                    .font(Theme.Typography.font(12, .semibold, relativeTo: .caption2))
                    .foregroundStyle(Theme.Colors.ice)
                    .frame(maxWidth: 44)
                    .environment(\.locale, locale)
            } minimal: {
                Image(systemName: context.state.phase.icon)
                    .foregroundStyle(Theme.Colors.ice)
            }
            .keylineTint(Theme.Colors.body)
        }
    }
}
