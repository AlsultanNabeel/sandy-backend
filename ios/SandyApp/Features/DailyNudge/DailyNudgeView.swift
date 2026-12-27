import SwiftUI

/// The answer to Sandy's question of the day, under her line on Today: a field and «أرسل», a
/// plain word when it did not go, and a way to stop her questions for good.
struct NudgeAnswerField: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DailyNudgeStore
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            HStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("nudge.answer.placeholder"), text: $store.answer)
                    .textFieldStyle(.plain)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                    .focused($focused)
                    .padding(.horizontal, Theme.Spacing.md)
                    .frame(minHeight: 44)
                    .background(Theme.Colors.card,
                                in: RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
                    .submitLabel(.send)
                    .onSubmit(send)
                Button(action: send) {
                    Group {
                        if store.submitting { ProgressView() } else { Text(lang.s("nudge.answer.send")) }
                    }
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .padding(.horizontal, Theme.Spacing.md)
                    .frame(minHeight: 44)
                    .background(Capsule().fill(Theme.Colors.accent))
                }
                .buttonStyle(PressScale())
                .disabled(store.submitting)
            }
            if store.sendFailed {
                Text(lang.s("nudge.answer.failed"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
            }
            Button {
                focused = false
                Task { await store.stopQuestions(api: state.api) }
                NoticeCenter.shared.post(lang.s("nudge.stopped"))
            } label: {
                Text(lang.s("nudge.stop"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PressScale())
            .disabled(store.submitting)
        }
    }

    private func send() {
        focused = false
        Task {
            await store.submit(api: state.api)
            if store.answered { Haptics.play(.success) }
        }
    }
}

/// The X beside the question of the day: not today.
struct NudgeSkipButton: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DailyNudgeStore

    var body: some View {
        Button {
            Haptics.play(.selection)
            Task {
                if await !store.skip(api: state.api) { NoticeCenter.shared.post(lang.s("nudge.skip.failed")) }
            }
        } label: {
            Image(systemName: "xmark")
                .scaledFont(13, weight: .semibold)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .disabled(store.submitting)
        .accessibilityLabel(lang.s("nudge.skip"))
    }
}
