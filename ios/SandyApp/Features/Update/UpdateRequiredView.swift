import SwiftUI

/// The whole screen when the server no longer serves this version of the app (a 426 or
/// `update_app` on any request or a call): what happened in a sentence, and one button that
/// asks the server again and goes on with the launch.
struct UpdateRequiredView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var checking = false

    var body: some View {
        ZStack {
            SandyBackground()
            VStack(spacing: Theme.Spacing.lg) {
                SandyAvatar(size: 140, mood: "hopeful")
                Text(lang.s("update.title"))
                    .font(.system(.largeTitle, design: .rounded, weight: .bold))
                    .foregroundColor(Theme.Colors.primaryText)
                    .multilineTextAlignment(.center)
                Text(lang.s("update.body"))
                    .font(.body)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                SandyButton(title: lang.s("update.retry"), systemImage: "arrow.clockwise",
                            isLoading: checking, fillWidth: true) {
                    checking = true
                    Task {
                        await state.recheckUpdate()
                        checking = false
                    }
                }
            }
            .padding(Theme.Spacing.lg)
        }
    }
}
