import SwiftUI

/// The whole screen when the server no longer serves this version of the app (a 426 or
/// `update_app` on any request or a call): what happened in a sentence, and one button that
/// asks the server again and goes on with the launch.
struct UpdateRequiredView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var checking = false

    var body: some View {
        StagePage(mood: "hopeful", title: lang.s("update.title"), line: lang.s("update.body")) {
            SandyButton(title: lang.s("update.retry"), isLoading: checking) {
                checking = true
                Task {
                    await state.recheckUpdate()
                    checking = false
                }
            }
        }
    }
}
