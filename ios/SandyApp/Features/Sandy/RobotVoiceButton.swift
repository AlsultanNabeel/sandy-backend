import SwiftUI

/// The chat's and the call's round button for his «reply on the robot» switch (`RobotVoice`):
/// filled while her replies come from the robot's speaker.
struct RobotVoiceButton: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var voice = RobotVoice.shared

    let size: CGFloat

    init(size: CGFloat = 40) {
        self.size = size
    }

    var body: some View {
        Button {
            Task { await voice.toggle(api: state.api) }
        } label: {
            ZStack {
                Circle()
                    .fill(voice.on ? AnyShapeStyle(Theme.Colors.accent) : AnyShapeStyle(Theme.Colors.surface))
                    .frame(width: size, height: size)
                    .overlay(Circle().stroke(voice.on ? Color.clear : Theme.Colors.border, lineWidth: 1))

                Image(systemName: voice.on ? "hifispeaker.fill" : "hifispeaker")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(voice.on ? Theme.Colors.onAccent : Theme.Colors.secondaryText)
            }
        }
        .buttonStyle(.plain)
        .disabled(voice.saving)
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: voice.on)
        .accessibilityLabel(lang.s(voice.on ? "chat.robotVoice.turnOff" : "chat.robotVoice.turnOn"))
    }
}

/// While the switch is on and no robot can speak: why, in a short line.
struct RobotVoiceNotice: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var voice = RobotVoice.shared

    var body: some View {
        if voice.on, !voice.why.isEmpty {
            Label(lang.s("chat.robotVoice.\(voice.why)"), systemImage: "hifispeaker.slash")
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(maxWidth: .infinity, alignment: .leading)
                .transition(.opacity)
        }
    }
}
