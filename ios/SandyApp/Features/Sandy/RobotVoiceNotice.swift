import SwiftUI

/// While the switch is on and no robot can speak: why, in a short line.
struct RobotVoiceNotice: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var voice = RobotVoice.shared

    var body: some View {
        if voice.on, !voice.why.isEmpty {
            Label(lang.s("chat.robotVoice.\(voice.why)"), systemImage: "hifispeaker.slash")
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.quiet)
                .frame(maxWidth: .infinity, alignment: .leading)
                .transition(.opacity)
        }
    }
}
