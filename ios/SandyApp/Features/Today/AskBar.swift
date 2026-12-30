import SwiftUI

/// «شو ببالك؟» — one field for everything, at the bottom of the rest of the day by the thumb.
/// Sandy decides whether it is a task, a reminder or an expense, answers right over it, and the
/// day above refreshes. Starts of sentences show only while it is focused, and change with the
/// time of day. Holding the mic opens the live call.
struct AskBar: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var rest = RestOfDay.shared
    let onDone: () async -> Void

    @State private var text = ""
    @State private var reply = ""
    @State private var thinking = false
    /// The same words again after a lost reply are the same message: never added twice.
    @State private var sends = RequestIDs()
    @State private var activity = ""
    /// How long an answer stands before the next waiting line goes.
    private static let readTime: Duration = .seconds(4)
    /// Each of her live lines stays long enough to be read.
    @State private var pacer = StepPacer()
    /// The mic was held while it is off for the app: say so, with the way to Settings.
    @State private var micBlocked = false
    @FocusState private var focused: Bool

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if thinking || !reply.isEmpty {
                answer.transition(.move(edge: .bottom).combined(with: .opacity))
            } else if focused && text.isEmpty {
                suggestions.transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if micBlocked { PermissionCard(kind: .mic) }
            field
        }
        .animation(Animation.sandy.reduced, value: reply)
        .animation(Animation.sandy.reduced, value: thinking)
        .animation(Animation.sandy.reduced, value: focused)
        // Opened to write (the quick-add shortcut and widget).
        .onChange(of: rest.writes, initial: true) { _, writes in
            guard writes else { return }
            focused = true
            rest.writes = false
        }
        .onChange(of: thinking) { _, now in SandyLight.shared.show(now ? .thinking : nil, from: .ask) }
        .task { sendWaiting() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBackOnline)) { _ in sendWaiting() }
    }

    private var field: some View {
        HStack(spacing: Theme.Spacing.sm) {
            TextField(lang.s("today.ask"), text: $text, axis: .vertical)
                .lineLimit(1...4)
                .focused($focused)
                .submitLabel(.send)
                .onSubmit(send)
                .frame(minHeight: 36)
            if trimmed.isEmpty {
                Image(systemName: "mic")
                    .roundButton(true)
                    .onLongPressGesture(minimumDuration: 0.35) {
                        if Permissions.shared.micDenied {
                            withAnimation { micBlocked = true }
                            return
                        }
                        Haptics.play(.listening)
                        DeepLinkRouter.shared.ask(.call)
                    }
                    .accessibilityLabel(lang.s("today.holdToTalk"))
                    .accessibilityAddTraits(.isButton)
                    .accessibilityAction { DeepLinkRouter.shared.ask(.call) }
            } else {
                Button(action: send) { Image(systemName: "arrow.up").roundButton(true) }
                    .buttonStyle(PressScale())
                    .disabled(thinking)
                    .accessibilityLabel(lang.s("a11y.send"))
            }
        }
        .writingField(focused)
    }

    /// The hour's part of the day: the starts he is likely to want then.
    static func suggestionsKey(hour: Int) -> String {
        switch hour {
        case 5..<12: return "today.suggest.morning"
        case 12..<17: return "today.suggest.afternoon"
        case 17..<23: return "today.suggest.evening"
        default: return "today.suggest.night"
        }
    }

    /// Starts of sentences Sandy understands: they teach what the field can do. They wrap,
    /// so none is ever cut at the edge.
    private var suggestions: some View {
        let key = Self.suggestionsKey(hour: Calendar.current.component(.hour, from: Date()))
        return ChipWrap(spacing: Theme.Spacing.sm) {
            ForEach(lang.list(key), id: \.self) { start in
                Button {
                    Haptics.play(.selection)
                    text = start + " "
                    focused = true
                } label: {
                    Text(start).chip()
                }
                .buttonStyle(PressScale())
            }
        }
    }

    private var answer: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            SandyAvatar(size: 28, mood: thinking ? "thinking" : "idle")
            if thinking && reply.isEmpty {
                // What she is doing when a tool runs; otherwise her waiting lines.
                if activity.isEmpty {
                    SandyWaiting(compact: true, showsFace: false)
                } else {
                    HStack(spacing: Theme.Spacing.sm) {
                        LoadingDots()
                        Text(activity)
                            .font(Theme.Typography.quiet)
                            .foregroundColor(Theme.Colors.quiet)
                    }
                }
            } else {
                ScrollView {
                    Text(reply)
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .scrollBounceBehavior(.basedOnSize)
                .frame(maxHeight: 220)
                .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            if !thinking {
                Button { reply = "" } label: {
                    Image(systemName: "xmark").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.quiet)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("a11y.dismissReply"))
            }
        }
        .padding(.leading, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.sm)
        .cardSurface()
    }

    /// A send that failed gives its words back to the field, unless something new was typed.
    static func textAfterFailure(sent: String, typed: String) -> String {
        typed.isEmpty ? sent : typed
    }

    /// Lines past their window come back to the field, all of them, over what he typed since.
    static func textWithExpired(_ lines: [String], typed: String) -> String {
        (lines + [typed]).filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// What the server said when it refused (today's limit); else that it did not get through.
    static func failure(_ error: Error) -> String {
        guard let refused = error as? APIError, refused.kind == .server, refused.code != "internal_error" else {
            return LanguageManager.shared.s("today.askFailed")
        }
        return refused.message
    }

    private func send() {
        let message = trimmed
        guard !message.isEmpty, !thinking else { return }
        text = ""
        focused = false
        Haptics.play(.send)
        go(message, id: sends.id(for: message))
    }

    /// Back online, or the bar back on screen: a line written with no internet goes by itself as
    /// the same message, inside `ChatStore.sendsItselfWithin`; past it, its words are back in the field.
    private func sendWaiting() {
        guard !thinking else { return }
        let (due, expired) = ChatStore.askBarDue(state.api)
        if !expired.isEmpty { text = Self.textWithExpired(expired.map(\.text), typed: text) }
        guard let line = due else { return }
        go(line.text, id: line.clientMsgId)
    }

    private func go(_ message: String, id: String) {
        reply = ""
        thinking = true
        Task {
            var sent = false
            do {
                let out = try await ChatStore.withConnectionRetry(onRetry: { reply = "" }, {
                    try await state.api.sendMessageStreaming(message, clientMsgId: id, onStep: { step, line in
                        pacer.say(ChatStep.text(step, line: line)) { activity = $0 }
                    }, onChunk: { partial in
                        reply = partial
                    })
                })
                sent = true
                sends.answered(message)
                ChatStore.forgetUnsent(state.api, [id])
                reply = out.reply
                RobotVoice.shared.heard(out.robotVoice)
                if let radio = out.radio { RadioPlayer.shared.apply(radio) } else { RadioPlayer.shared.heard() }
                if let made = out.undo { ChatStep.offerUndo(made, api: state.api) }
                Announce.say(String(format: lang.s("a11y.replyArrived"), reply))
            } catch {
                sends.failed(message, error)
                if LoadableStore.isConnectionError(error) {
                    // Kept with chat's lines written offline; it goes by itself when the line is back.
                    ChatStore.keepWaiting(state.api, cid: ChatStore.askBarCid, clientMsgId: id, text: message,
                                          since: Date())
                    reply = lang.s("today.askWaiting")
                } else {
                    ChatStore.forgetUnsent(state.api, [id])
                    reply = Self.failure(error)
                    text = Self.textAfterFailure(sent: message, typed: text)
                }
                Announce.say(reply)
            }
            thinking = false
            pacer.stop()
            activity = ""
            await onDone()
            guard sent, ChatStore.unsent(state.api).contains(where: { $0.cid == ChatStore.askBarCid }) else { return }
            // Another line written offline: it goes too, once this answer was there to read.
            try? await Task.sleep(for: Self.readTime)
            sendWaiting()
        }
    }
}
