import SwiftUI

/// How she is connected, in a line: «متّصل · الواي فاي ممتازة», or how long she has been off.
enum RobotStatus {
    @MainActor
    static func line(_ node: RobotLiveNode, now: Date = Date(), lang: LanguageManager = .shared) -> String {
        if node.online {
            let on = lang.s("robot.status.online")
            guard let rssi = node.rssi else { return on }
            return on + " · " + lang.s("robot.live.wifi") + " " + lang.s(wifiKey(rssi))
        }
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

/// Her moods as small windows into her home, the one she is in ringed.
struct RobotMoods: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore

    private let columns = [GridItem(.adaptive(minimum: 88), spacing: Theme.Spacing.md)]

    var body: some View {
        LazyVGrid(columns: columns, spacing: Theme.Spacing.lg) {
            ForEach(store.moods, id: \.self) { mood in moodButton(mood) }
        }
    }

    private func moodButton(_ mood: String) -> some View {
        let selected = store.displayMood == mood
        return Button {
            Haptics.play(.selection)
            Task { await store.show(mood: mood, api: state.api) }
        } label: {
            VStack(spacing: Theme.Spacing.sm) {
                SandyFigure(size: 72, look: .portrait, mood: mood, moves: false)
                    .overlay(Circle().stroke(selected ? Theme.Colors.rim : .clear, lineWidth: 3).padding(-4))
                Text(Self.label("mood", mood, lang))
                    .font(selected ? Theme.Typography.label : Theme.Typography.quiet)
                    .foregroundColor(selected ? Theme.Colors.eye : Theme.Colors.quiet)
                    .multilineTextAlignment(.center)
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(PressScale())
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
