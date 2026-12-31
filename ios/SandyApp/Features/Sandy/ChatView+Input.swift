import SwiftUI

extension ChatView {
    // MARK: - شريط الإدخال

    var inputBar: some View {
        VStack(spacing: Theme.Spacing.xs) {
            if store.editing != nil { editBanner }
            if !composer.items.isEmpty { AttachmentStrip(composer: composer) }
            if !composer.notice.isEmpty {
                Text(composer.notice)
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.warning)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            RobotVoiceNotice()
            inputRow
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .padding(.vertical, Theme.Spacing.sm)
        .background(Theme.Colors.home.ignoresSafeArea(edges: .bottom))
    }

    private var editBanner: some View {
        HStack {
            // An older line: he is told what goes with it before he sends.
            Label(lang.s(store.editingOlder ? "chat.editingOlder" : "chat.editing"), systemImage: "pencil")
                .font(Theme.Typography.quiet)
                .foregroundColor(store.editingOlder ? Theme.Colors.warning : Theme.Colors.quiet)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            Button(lang.s("chat.cancelEdit")) {
                store.editing = nil
                input = ""
            }
            .buttonStyle(.sandy(.link, wide: false))
        }
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: 0) {
            AttachButton(composer: composer)
            if inputFocused {
                Button(action: dismissKeyboard) {
                    Image(systemName: "keyboard.chevron.compact.down").bareButton()
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("common.done"))
            }
            TextField(lang.s("chat.placeholder"), text: $input, axis: .vertical)
                .focused($inputFocused)
                .lineLimit(1...5)
                .frame(minHeight: 44)
                .padding(.horizontal, Theme.Spacing.xs)
                // إصلاح (2): Return (submit) ما يضيف سطر فاضي ولا يرسل لو النص فاضي —
                // نطمّن أولًا ثم نرسل فقط لو في نص فعلي.
                .onSubmit { handleReturn() }
                .id(fieldID)
                .onChange(of: input) { _, value in
                    if sentEcho?.isEcho(value) == true { input = "" }
                }
            mainButton
        }
        .writingField(inputFocused, leading: Theme.Spacing.xs)
    }

    /// The one button at the field's end: stops a reply on its way (keeping what already arrived),
    /// sends what is written, or calls her when nothing is.
    @ViewBuilder private var mainButton: some View {
        if store.replying {
            round("stop", "a11y.stop") { store.stop(api: state.api) }
        } else if trimmedInput.isEmpty && composer.items.isEmpty {
            TalkButton(place: "sandy")
        } else {
            // إصلاح (3): مستحيل ترسل رسالة فاضية — الزر معطّل ما لم يوجد نص فعلي.
            round("arrow.up", "chat.send", action: send)
                .disabled(!canSend)
                .opacity(canSend ? 1 : 0.4)
        }
    }

    private func round(_ icon: String, _ label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: icon).roundButton(true) }
            .buttonStyle(PressScale())
            .accessibilityLabel(lang.s(label))
    }

    /// A message as it reads: Sandy's without its Markdown marks, his as he typed it.
    func words(_ m: ChatMessage) -> String {
        m.role == "user" ? m.text : ChatMarkdown.plain(m.text)
    }

    /// One message: held down it opens what can be done with it, and what belongs to it stands under it.
    @ViewBuilder
    func messageRow(_ m: ChatMessage) -> some View {
        let newest = m.id == store.messages.last?.id
        // Equatable row: a streamed chunk re-renders only the growing bubble.
        ChatBubbleRow(isUser: m.role == "user", text: m.role == "user" ? m.text : m.parts.shownText(m.text),
                      failed: m.failed, attachments: m.attachments,
                      liveJob: m.liveJob, boards: m.boards, jobs: m.jobs,
                      mood: newest ? (store.replying ? "speaking" : "idle") : nil)
            .equatable()
            .contentShape(Rectangle())
            .onLongPressGesture {
                Haptics.play(.selection)
                MessageActionsTip().invalidate(reason: .actionPerformed)
                acting = m
            }
            .accessibilityAction(named: lang.s("chat.copy")) { UIPasteboard.general.string = words(m) }
            .accessibilityAction(named: lang.s("control.node.more")) { acting = m }
            .id(m.id)
        if m.role == "sandy", !m.parts.isEmpty {
            ChatPartsView(parts: m.parts, text: m.text,
                          enabled: !store.replying && !store.stopping && services.busy == nil) { part in
                if case .send = part { speech.stopSpeaking() }
                speak { await tapped(part, on: m.id) }
            }
            .padding(.leading, ChatBubbleRow.beside)
        }
        if m.role == "sandy", let heard = m.robotVoice {
            under(lang.s(heard.lineKey), heard.spoken ? "hifispeaker" : "hifispeaker.slash")
        }
        if let line = m.allowanceLine { under(line, "chart.pie") }
        if let line = m.undoneLine { under(line, "arrow.uturn.backward").transition(.opacity) }
        if m.failed { retryButton(m) }
    }

    /// A quiet line under one of her replies.
    private func under(_ line: String, _ icon: String) -> some View {
        Label(line, systemImage: icon)
            .font(Theme.Typography.quiet)
            .foregroundColor(Theme.Colors.quiet)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, ChatBubbleRow.beside)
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
            HStack(spacing: 0) {
                Spacer()
                Button {
                    speak { await store.retry(api: state.api, m) }
                } label: {
                    Label(lang.s(words), systemImage: icon)
                        .font(Theme.Typography.label)
                        .foregroundColor(Theme.Colors.warning)
                        .frame(minHeight: 44)
                }
                if m.offlineSince != nil {
                    Button { store.dropWaiting(state.api, m) } label: {
                        Image(systemName: "trash")
                            .symbol(Theme.Icon.sm)
                            .foregroundColor(Theme.Colors.quiet)
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel(lang.s("chat.offline.delete"))
                }
            }
            .buttonStyle(PressScale())
            .disabled(store.replying || store.stopping)
        }
    }

    func edit(_ m: ChatMessage) {
        sentEcho = nil              // the line he edits is no echo
        input = m.text
        store.editing = m.id
        inputFocused = true
    }

    func regenerate() {
        speech.stopSpeaking()
        speak { await store.regenerate(api: state.api) }
    }

    /// Runs a send and reads the reply aloud when voice replies are on.
    func speak(_ run: @escaping () async -> String?) {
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

    /// Something said to her with one tap. While a reply is on its way it waits in the field.
    func say(_ words: String) {
        guard !store.sending, !store.replying else {
            input = words
            return
        }
        speech.stopSpeaking()
        speak { await store.send(api: state.api, text: words, attachments: [], picks: []) }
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

/// What can be done with a message: copy, share and pick text on every one; write the last reply
/// again; have the robot say the next ones; edit a line of his; drop one that waits for the internet.
struct MessageActions: View {
    let chat: ChatView
    let message: ChatMessage
    let close: () -> Void
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var robot = RobotVoice.shared

    private var store: ChatStore { chat.store }
    private var free: Bool { !store.replying && !store.stopping }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(lang.s(message.role == "sandy" ? "chat.herAnswer" : "chat.yourLine"))
            SandyCard { actions }.buttonStyle(.rowAction)
        }
    }

    @ViewBuilder private var actions: some View {
        row("chat.copy", "doc.on.doc") { UIPasteboard.general.string = chat.words(message) }
        ShareLink(item: chat.words(message)) {
            SandyRow(icon: "square.and.arrow.up", title: lang.s("chat.share"))
        }
        row("chat.selectText", "text.cursor") { chat.selecting = SelectableMessage(text: chat.words(message)) }
        if message.role == "sandy" {
            if free, message.id == store.messages.last?.id {
                row("chat.regenerate", "arrow.clockwise") { chat.regenerate() }
            }
            row(robot.on ? "chat.robotVoice.turnOff" : "chat.robotVoice.turnOn", "hifispeaker") {
                Task { await robot.toggle(api: state.api) }
            }
        }
        if free, store.canEdit(message) { row("chat.editMessage", "pencil") { chat.edit(message) } }
        if free, message.offlineSince != nil {
            row("chat.offline.delete", "trash") { store.dropWaiting(state.api, message) }
        }
    }

    private func row(_ title: String, _ icon: String, _ run: @escaping () -> Void) -> some View {
        Button {
            close()
            run()
        } label: { SandyRow(icon: icon, title: lang.s(title)) }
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
