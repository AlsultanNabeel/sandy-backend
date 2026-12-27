import SwiftUI

extension ChatView {
    // MARK: - شريط الإدخال

    var inputBar: some View {
        VStack(spacing: Theme.Spacing.xs) {
            if store.editing != nil { editBanner }
            if !composer.items.isEmpty { AttachmentStrip(composer: composer) }
            if !composer.notice.isEmpty {
                Text(composer.notice)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            RobotVoiceNotice()
            inputRow
        }
        .padding(Theme.Spacing.md)
        // The input bar: the screen's own colour with a hairline over it.
        .background(
            Rectangle()
                .fill(Theme.Colors.background)
                .ignoresSafeArea(edges: .bottom)
                .overlay(alignment: .top) {
                    Rectangle().fill(Theme.Colors.accent.opacity(0.18)).frame(height: 1)
                }
        )
    }

    private var editBanner: some View {
        HStack {
            // An older line: he is told what goes with it before he sends.
            Label(lang.s(store.editingOlder ? "chat.editingOlder" : "chat.editing"), systemImage: "pencil")
                .font(Theme.Typography.caption)
                .foregroundColor(store.editingOlder ? Theme.Colors.warn : Theme.Colors.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            Button(lang.s("chat.cancelEdit")) {
                store.editing = nil
                input = ""
            }
            .font(Theme.Typography.caption)
            .foregroundColor(Theme.Colors.accent)
        }
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
            AttachButton(composer: composer)
            // His «reply on the robot» switch: she answers from the robot's speaker.
            RobotVoiceButton(size: ChatMetrics.control)
            if inputFocused { hideKeyboardButton } else { liveCallButton }

            TextField(lang.s("chat.placeholder"), text: $input, axis: .vertical)
                .focused($inputFocused)
                .font(Theme.Typography.body)
                .lineLimit(1...5)
                .padding(.vertical, Theme.Spacing.sm)
                .padding(.horizontal, Theme.Spacing.md)
                .background(Theme.Colors.surface)
                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                        .stroke(Theme.Colors.border, lineWidth: 1)
                )
                // إصلاح (2): Return (submit) ما يضيف سطر فاضي ولا يرسل لو النص فاضي —
                // نطمّن أولًا ثم نرسل فقط لو في نص فعلي.
                .onSubmit { handleReturn() }
                .id(fieldID)
                .onChange(of: input) { _, value in
                    if sentEcho?.isEcho(value) == true { input = "" }
                }

            if store.replying {
                stopButton
            } else {
                sendButton
            }
        }
    }

    /// While a reply is coming: stops it, keeping what already arrived.
    private var stopButton: some View {
        Button { store.stop(api: state.api) } label: {
            ZStack {
                Circle()
                    .fill(Theme.Colors.accent)
                    .frame(width: ChatMetrics.control, height: ChatMetrics.control)
                Image(systemName: "stop.fill")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.onAccent)
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(lang.s("a11y.stop"))
    }

    /// He found the menu: the tip that teaches it goes.
    private func usedMenu() { MessageActionsTip().invalidate(reason: .actionPerformed) }

    /// Copy, share and pick text on every message; write the last reply again; edit a
    /// line of yours.
    @ViewBuilder
    private func menu(for m: ChatMessage) -> some View {
        Button { usedMenu(); UIPasteboard.general.string = words(m) } label: {
            Label(lang.s("chat.copy"), systemImage: "doc.on.doc")
        }
        ShareLink(item: words(m)) { Label(lang.s("chat.share"), systemImage: "square.and.arrow.up") }
        Button { usedMenu(); selecting = SelectableMessage(text: words(m)) } label: {
            Label(lang.s("chat.selectText"), systemImage: "selection.pin.in.out")
        }
        if !store.replying, !store.stopping, m.role == "sandy", m.id == store.messages.last?.id {
            Button { usedMenu(); regenerate() } label: {
                Label(lang.s("chat.regenerate"), systemImage: "arrow.clockwise")
            }
        }
        if !store.replying, !store.stopping, store.canEdit(m) {
            Button {
                usedMenu()
                sentEcho = nil              // the line he edits is no echo
                input = m.text
                store.editing = m.id
                inputFocused = true
            } label: {
                Label(lang.s("chat.editMessage"), systemImage: "pencil")
            }
        }
        if !store.replying, !store.stopping, m.offlineSince != nil {
            Button(role: .destructive) { store.dropWaiting(state.api, m) } label: {
                Label(lang.s("chat.offline.delete"), systemImage: "trash")
            }
        }
    }

    /// A message as it reads: Sandy's without its Markdown marks, his as he typed it.
    private func words(_ m: ChatMessage) -> String {
        m.role == "user" ? m.text : ChatMarkdown.plain(m.text)
    }

    /// One message: its bubble with the long-press menu, and «أعد المحاولة» under a failed one.
    @ViewBuilder
    func messageRow(_ m: ChatMessage) -> some View {
        // Equatable row: a streamed chunk re-renders only the growing bubble.
        ChatBubbleRow(isUser: m.role == "user", text: m.role == "user" ? m.text : m.parts.shownText(m.text),
                      failed: m.failed, attachments: m.attachments,
                      liveJob: m.liveJob, boards: m.boards, jobs: m.jobs,
                      newest: m.id == store.messages.last?.id)
            .equatable()
            .contextMenu { menu(for: m) }
            .accessibilityAction(named: lang.s("chat.copy")) { UIPasteboard.general.string = words(m) }
            .id(m.id)
        if m.role == "sandy", !m.parts.isEmpty {
            // Under the words, in line with them (past the avatar).
            ChatPartsView(parts: m.parts, text: m.text,
                          enabled: !store.replying && !store.stopping && services.busy == nil) { part in
                if case .send = part { speech.stopSpeaking() }
                speak { await tapped(part, on: m.id) }
            }
            .padding(.leading, ChatMetrics.avatar + Theme.Spacing.sm)
        }
        if m.role == "sandy", let heard = m.robotVoice {
            Label(lang.s(heard.lineKey), systemImage: heard.spoken ? "hifispeaker" : "hifispeaker.slash")
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .padding(.leading, ChatMetrics.avatar + Theme.Spacing.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        if let line = m.allowanceLine {
            Label(line, systemImage: "chart.pie")
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, ChatMetrics.avatar + Theme.Spacing.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        if let line = m.undoneLine {
            Label(line, systemImage: "arrow.uturn.backward")
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .padding(.leading, ChatMetrics.avatar + Theme.Spacing.sm)
                .frame(maxWidth: .infinity, alignment: .leading)
                .transition(.opacity.combined(with: .move(edge: .top)))
        }
        if m.failed { retryButton(m) }
    }

    private func tapped(_ part: ChatPart, on id: UUID) async -> String? {
        guard case .connect = part else { return await store.act(api: state.api, part, on: id) }
        speech.stopSpeaking()
        return await store.connect(api: state.api, part, on: id, through: services) { page in
            try await webSignIn.authenticate(using: page, callbackURLScheme: "sandy")
        }
    }

    /// Under a line that did not go through: written offline, it waits for the internet and goes
    /// by itself, and past its window asks; a tap sends it now in every case, and the bin beside it
    /// drops it unsent.
    private func retryButton(_ m: ChatMessage) -> some View {
        TimelineView(.periodic(from: .now, by: 30)) { _ in
            let (words, icon) = m.offlineSince == nil ? ("chat.retry", "arrow.clockwise")
                : store.asksFirst(m) ? ("chat.offline.ask", "paperplane") : ("chat.offline.waiting", "wifi.slash")
            HStack {
                Spacer()
                Button {
                    speak { await store.retry(api: state.api, m) }
                } label: {
                    Label(lang.s(words), systemImage: icon)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.warn)
                }
                .buttonStyle(.plain)
                .disabled(store.replying || store.stopping)
                if m.offlineSince != nil {
                    Button { store.dropWaiting(state.api, m) } label: {
                        Image(systemName: "trash")
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .padding(.horizontal, Theme.Spacing.sm)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(store.replying || store.stopping)
                    .accessibilityLabel(lang.s("chat.offline.delete"))
                }
            }
        }
    }

    private func regenerate() {
        speech.stopSpeaking()
        speak { await store.regenerate(api: state.api) }
    }

    /// Runs a send and reads the reply aloud when voice replies are on.
    private func speak(_ run: @escaping () async -> String?) {
        Task {
            let reply = await run()
            // Said by the robot already: the phone does not say it a second time.
            if voiceReplies, onScreen, let reply, !RobotVoice.shared.spokeLast {
                speech.readReply(reply, localeID: voiceLocaleID) { piece in
                    try? await state.api.synthesizeVoice(text: piece)
                }
            }
        }
    }

    /// زر المكالمة الحيّة — يفتح شاشة الصوت (تحكي وساندي ترد بصوتها).
    private var liveCallButton: some View {
        Button {
            dismissKeyboard()
            showLive = true
        } label: {
            ZStack {
                Circle()
                    .fill(Theme.Colors.surface)
                    .frame(width: ChatMetrics.control, height: ChatMetrics.control)
                    .overlay(Circle().stroke(Theme.Colors.border, lineWidth: 1))

                Image(systemName: "waveform")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(lang.s("chat.liveCall"))
    }

    /// While typing, in the live call's place: puts the keyboard away.
    private var hideKeyboardButton: some View {
        Button(action: dismissKeyboard) {
            ZStack {
                Circle()
                    .fill(Theme.Colors.surface)
                    .frame(width: ChatMetrics.control, height: ChatMetrics.control)
                    .overlay(Circle().stroke(Theme.Colors.border, lineWidth: 1))

                Image(systemName: "keyboard.chevron.compact.down")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(lang.s("common.done"))
    }

    private var sendButton: some View {
        Button(action: send) {
            ZStack {
                Circle()
                    .fill(
                        canSend
                            ? AnyShapeStyle(Theme.Colors.accent)
                            : AnyShapeStyle(Theme.Colors.accent.opacity(0.18))
                    )
                    .frame(width: ChatMetrics.control, height: ChatMetrics.control)

                // While she replies the stop button stands here instead.
                Image(systemName: "paperplane.fill")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(canSend ? Theme.Colors.onAccent : Theme.Colors.accentDeep.opacity(0.5))
            }
        }
        .buttonStyle(.plain)
        // إصلاح (3): مستحيل ترسل رسالة فاضية — الزر معطّل ما لم يوجد نص فعلي.
        .disabled(!canSend)
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: canSend)
        .accessibilityLabel(lang.s("chat.send"))
    }

    // MARK: - الأفعال

    /// يخفي لوحة المفاتيح (نقر بالخلفية / زر إخفاء الكيبورد).
    func dismissKeyboard() {
        inputFocused = false
        UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }

    /// إصلاح (2): عند ضغط Return — لو النص فاضي ما نعمل شيء (ولا حتى نضيف سطر)؛
    /// لو في نص فعلي نرسل.
    private func handleReturn() {
        guard !trimmedInput.isEmpty else {
            // نظّف أي مسافات/أسطر فاضية تسرّبت، وخلّي الحقل فاضيًا فعلًا.
            input = ""
            return
        }
        send()
    }

    /// يرسل الرسالة. إصلاح (3): يرجع مبكّرًا لو النص (بعد التنظيف) فاضي —
    /// فمستحيل توصل رسالة فاضية للباك-إند. الستور يملك الإرسال + الحفظ التلقائي،
    /// والـView يتكفّل بصوت ساندي (لأنه يملك محرّك الصوت).
    private func send() {
        let dictating = finishComposing()
        let text = trimmedInput
        let attachments = composer.outgoing
        guard !text.isEmpty || !attachments.isEmpty, !store.sending, !composer.holdsSend else {
            input = ""
            return
        }

        let picks = composer.keepWaiting(state.api)
        clearField(sent: text, dictating: dictating)
        composer.clear()
        speech.stopSpeaking()               // لو عم تقرأ رد قديم، تسكت

        // ساندي تقرأ ردها بصوت جيميني الحقيقي (لو السمّاعة شغّالة).
        if let line = store.editing {
            store.editing = nil
            speak { await store.edit(api: state.api, line, to: text, adding: attachments, picks: picks) }
        } else {
            speak { await store.send(api: state.api, text: text, attachments: attachments, picks: picks) }
        }
    }

    /// What the keyboard still holds as marked text is committed, so the line sent is all of it.
    /// Says whether dictation is running in the field.
    private func finishComposing() -> Bool {
        guard let field = UIResponder.current as? (UIResponder & UITextInput) else { return false }
        if field.textInputMode?.primaryLanguage == "dictation" { return true }
        if field.markedTextRange != nil { field.unmarkText() }
        return false
    }

    /// Empties the field after a send. 11 Dec: the line sent sometimes stayed in it, mostly
    /// after dictation, whose text committed after the field was cleared. While dictating the
    /// field is replaced by a fresh one (dictation ends with the old one); and for a short while
    /// the line coming back is taken out, now and once more on the next pass.
    private func clearField(sent: String, dictating: Bool) {
        sentEcho = SentEcho(text: sent)
        if dictating {
            inputFocused = false
            fieldID += 1
        }
        input = ""
        DispatchQueue.main.async {
            if sentEcho?.isEcho(input) == true { input = "" }
        }
    }
}

/// The line just sent, for a short while after the send: the text field can put it back after
/// it was cleared (dictation's text committing late, a correction landing on its last word).
struct SentEcho {
    let text: String
    var at = Date()
    static let window: TimeInterval = 2

    /// The field's new value is the line sent, or a piece of it, coming back. One letter is
    /// never an echo: it is his next line starting.
    func isEcho(_ value: String, now: Date = Date()) -> Bool {
        let v = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !v.isEmpty, now.timeIntervalSince(at) < Self.window else { return false }
        return v == text || (v.count > 1 && text.contains(v))
    }
}

extension UIResponder {
    private static weak var found: UIResponder?

    /// The first responder now (the field being typed in), found by sending it an action.
    @MainActor static var current: UIResponder? {
        found = nil
        UIApplication.shared.sendAction(#selector(foundFirstResponder), to: nil, from: nil, for: nil)
        return found
    }

    @objc private func foundFirstResponder() { UIResponder.found = self }
}
