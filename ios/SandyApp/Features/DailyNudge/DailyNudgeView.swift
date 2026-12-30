import SwiftUI

/// The answer to Sandy's question of the day, under her line: a field and «أرسل», a plain word when
/// it did not go, a way past it for today and one that stops her questions for good.
struct NudgeAnswerField: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DailyNudgeStore
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            TextField(lang.s("nudge.answer.placeholder"), text: $store.answer)
                .focused($focused)
                .sandyField()
                .submitLabel(.send)
                .onSubmit(send)
            if store.sendFailed {
                Text(lang.s("nudge.answer.failed"))
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.warning)
            }
            SandyButton(title: lang.s("nudge.answer.send"), isLoading: store.submitting, action: send)
            HStack(spacing: 0) {
                Button(lang.s("nudge.skip"), action: skip)
                Button(lang.s("nudge.stop"), action: stop)
            }
            .buttonStyle(.sandyLink)
        }
        .disabled(store.submitting)
    }

    private func send() {
        focused = false
        Task {
            await store.submit(api: state.api)
            if store.answered { Haptics.play(.success) }
        }
    }

    private func skip() {
        Haptics.play(.selection)
        focused = false
        Task {
            if await !store.skip(api: state.api) { NoticeCenter.shared.post(lang.s("nudge.skip.failed")) }
        }
    }

    private func stop() {
        focused = false
        Task { await store.stopQuestions(api: state.api) }
        NoticeCenter.shared.post(lang.s("nudge.stopped"))
    }
}
