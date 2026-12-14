import SwiftUI

/// The robot screen's one status line (owner, 14 Dec): connected, or how long she has been
/// off with «شو أعمل؟» opening the check. Read from `RobotStore`'s pulse.
struct RobotStatusLine: View {
    @EnvironmentObject var lang: LanguageManager
    let node: RobotLiveNode

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Circle()
                .fill(node.online ? Theme.Colors.success : Theme.Colors.tertiaryText)
                .frame(width: 9, height: 9)
                .accessibilityHidden(true)
            Text(Self.line(node, lang: lang))
                .font(Theme.Typography.headline)
                .foregroundColor(node.online ? Theme.Colors.primaryText : Theme.Colors.secondaryText)
                .contentTransition(.opacity)
            Spacer(minLength: Theme.Spacing.sm)
            if node.online {
                if let rssi = node.rssi {
                    Label(lang.s(Self.wifiKey(rssi)), systemImage: rssi >= -75 ? "wifi" : "wifi.exclamationmark")
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .accessibilityLabel(lang.s("robot.live.wifi") + " " + lang.s(Self.wifiKey(rssi)))
                }
            } else {
                NavigationLink { DiagnoseView() } label: {
                    Text(lang.s("robot.status.whatToDo"))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
            }
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.xs)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(Theme.Colors.card))
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: node.online)
    }

    /// «متّصل», or «مفصول من ٣ ساعات» from her last heartbeat.
    @MainActor
    static func line(_ node: RobotLiveNode, now: Date = Date(), lang: LanguageManager = .shared) -> String {
        if node.online { return lang.s("robot.status.online") }
        guard let seen = node.lastSeen else { return lang.s("robot.status.offline") }
        return String(format: lang.s("robot.status.offlineSince"), AppLocale.span(now.timeIntervalSince(seen)))
    }

    static func wifiKey(_ rssi: Int) -> String {
        switch rssi {
        case -55...0: return "robot.live.wifi.excellent"
        case -67 ..< -55: return "robot.live.wifi.good"
        case -75 ..< -67: return "robot.live.wifi.fair"
        default: return "robot.live.wifi.weak"
        }
    }
}

/// Her face: the mood she shows now, big, and the moods to pick from in one row.
struct RobotMoods: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    let enabled: Bool

    var body: some View {
        let moods = store.values(SandyMood.Device.face, fallback: SandyMood.all)
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(spacing: Theme.Spacing.md) {
                SandyRobot(size: 58, animated: enabled, mood: store.displayMood)
                    .frame(width: 64, height: 84)
                    .animation(Animation.spring(response: 0.4, dampingFraction: 0.75).reduced, value: store.displayMood)
                    .accessibilityHidden(true)
                Text(String(format: lang.s("robot.live.currentMood"), Self.label("mood", store.displayMood, lang)))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: Theme.Spacing.sm) {
                    ForEach(moods, id: \.self) { mood in moodButton(mood) }
                }
                .padding(.vertical, 2)
            }
        }
    }

    private func moodButton(_ mood: String) -> some View {
        let selected = store.displayMood == mood
        return Button {
            Haptics.play(.selection)
            Task { await store.send(api: state.api, device: SandyMood.Device.face, value: mood) }
        } label: {
            VStack(spacing: Theme.Spacing.xs) {
                SandyRobot(size: 24, animated: false, mood: mood)
                    .frame(height: 40)
                Text(Self.label("mood", mood, lang))
                    .scaledFont(11, weight: .medium, design: .rounded)
                    .foregroundColor(selected ? Theme.Colors.primaryText : Theme.Colors.secondaryText)
                    .lineLimit(1)
            }
            .frame(width: 64)
            .padding(.vertical, Theme.Spacing.sm)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                .fill(selected ? Theme.Colors.surface : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                .stroke(selected ? Theme.Colors.accent.opacity(0.6) : Theme.Colors.hairline, lineWidth: 1))
        }
        .buttonStyle(PressScale())
        .disabled(!enabled || store.demo)
        .accessibilityLabel(Self.label("mood", mood, lang))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// A value's name in his language; one a newer firmware added shows as it is.
    @MainActor
    static func label(_ prefix: String, _ value: String, _ lang: LanguageManager) -> String {
        let key = "robot." + prefix + "." + value
        let s = lang.s(key)
        return s == key ? value.replacingOccurrences(of: "_", with: " ") : s
    }
}
