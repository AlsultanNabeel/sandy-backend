import SwiftUI

/// شاشة المحادثة مع ساندي.
///
/// إصلاحات الأخطاء (طلب المالك):
///  1) لوحة المفاتيح ما كانت تنزل — صار فيها: سحب لإخفائها، نقر بأي مكان يخفيها،
///     وزر بشريط الإدخال نفسه يخفيها أثناء الكتابة.
///  2) زر Return كان يضيف سطر فاضي ويرسل — صار نطمّن (trim) قبل أي إرسال،
///     وما نضيف سطر فاضي ولا نرسل لو النص فاضي.
///  3) رسائل فاضية كانت توصل الباك-إند — صار الإرسال مستحيل لو النص فاضي:
///     الزر معطّل و send() يرجع مبكّرًا.
///
/// + حيوية: ظهور الفقاعات بحركة (scale+opacity)، مؤشّر "ساندي تكتب…" بنقاط
/// متحرّكة أثناء الانتظار، وفقاعات بألوان/حواف ساندي مع أفاتار صغير لها،
/// والأخطاء تظهر كـ SandyNotice دافئ بدل فقاعة حمراء.
struct ChatView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var scenePhase

    /// مصدر الحقيقة للمحادثة: الرسائل + الإرسال + الحفظ + سجل السيشنات، مستقل عن
    /// دورة حياة الشاشة (التنقّل بين التبويبات ما يمسح المحادثة، وتُحفظ تلقائيًا).
    @StateObject private var store = ChatStore()

    @State private var input = ""
    /// عرض ورقة سجل المحادثات.
    @State private var showHistory = false

    /// التحكم بتركيز حقل الإدخال — لإخفاء/إظهار الكيبورد برمجيًا.
    @FocusState private var inputFocused: Bool
    /// The line just sent: the field putting it back (dictation committing late) is taken out.
    @State private var sentEcho: SentEcho?
    /// Bumped to put a fresh, empty field in place: a send while dictating ends the dictation
    /// with the old field, so nothing it still holds lands in the new one.
    @State private var fieldID = 0
    /// While he types, the title bar steps aside, so the last reply and the line before it stay
    /// in view (11 Dec).
    @State private var chromeHidden = false
    /// The list shows its end (or near it).
    @State private var atBottom = true
    /// It did as the keyboard began to move: it is put at the end again once it has.
    @State private var keepBottom = false

    /// محرّك الصوت — مكالمة حيّة + قراءة ردود الكتابة بصوت ساندي.
    @StateObject private var speech = SpeechManager()
    /// Photos and documents picked for the next message.
    @StateObject private var composer = AttachmentComposer()
    /// هل ساندي تقرأ ردود الكتابة بصوت؟ (a switch in the history sheet, kept).
    @AppStorage("sandy_voice_replies") private var voiceReplies = true
    /// عرض شاشة المكالمة الصوتية الحيّة.
    @State private var showLive = false
    /// A message opened for picking part of its text.
    @State private var selecting: SelectableMessage?

    /// لغة التعرّف/الصوت تتبع لغة التطبيق.
    private var voiceLocaleID: String { lang.lang == .ar ? "ar-SA" : "en-US" }

    /// النص بعد التنظيف — مصدر وحيد للحقيقة لتعطيل الزر ومنع الإرسال الفاضي.
    private var trimmedInput: String {
        input.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// هل يُسمح بالإرسال الآن؟ (مو مرسل حاليًا + في نص فعلي).
    private var canSend: Bool {
        !store.sending && !composer.busy && (!trimmedInput.isEmpty || !composer.ready.isEmpty)
    }

    var body: some View {
        VStack(spacing: 0) {
            messageList
            inputBar
        }
        // الخلفية موحّدة على مستوى MainTabView — لا نكرّرها هون (طبقة مهدورة).
        .navigationTitle(lang.s("chat.title"))
        .navigationBarTitleDisplayMode(.inline)
        // No bar over the keyboard: its «تم» sometimes sat on top of the send button (11 Dec).
        // The input row has its own button to put the keyboard away while typing.
        .toolbar {
            // سجل المحادثات — يفتح قائمة السيشنات السابقة + بحث.
            ToolbarItem(placement: .navigationBarLeading) {
                Button { showHistory = true } label: {
                    Image(systemName: "clock.arrow.circlepath")
                        .foregroundColor(Theme.Colors.accent)
                }
                .accessibilityLabel(lang.s("chat.history"))
            }
            ToolbarItem(placement: .navigationBarTrailing) {
                // محادثة جديدة — يحفظ الحالية بالسجل ويبدأ نظيفة.
                Button { store.startNew(api: state.api) } label: {
                    Image(systemName: "square.and.pencil")
                        .foregroundColor(Theme.Colors.accent)
                }
                .accessibilityLabel(lang.s("chat.new"))
            }
        }
        .toolbar(chromeHidden ? .hidden : .automatic, for: .navigationBar)
        .onChange(of: inputFocused) { _, focused in
            withAnimation(Animation.easeInOut(duration: 0.25).reduced) { chromeHidden = focused }
        }
        .task { await store.bootstrap(api: state.api) }
        // What a fill asked from here writes on its own shows while the chat is open: one look
        // when a conversation where a fill was started opens, then every five seconds only while
        // one is open.
        .task(id: store.currentID) { await store.followFills(api: state.api) }
        .task(id: store.followingFill) {
            while store.followingFill, !Task.isCancelled {
                try? await Task.sleep(for: .seconds(5))
                if scenePhase == .active, !Task.isCancelled { await store.followFills(api: state.api) }
            }
        }
        // Background work started here ended: what Sandy wrote with its result shows.
        .onReceive(NotificationCenter.default.publisher(for: .sandyJobEnded)) { note in
            Task { await store.refresh(api: state.api, endedJob: note.object as? String) }
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active else { return }
            Task {
                await store.refresh(api: state.api)
                await store.followFills(api: state.api)
            }
        }
        // An edit ended by opening another conversation takes its line out of the field too.
        .onChange(of: store.editingLast) { _, editing in if !editing { input = "" } }
        // «احكيلها» on a detail card: the row named in the field, ready for his words.
        .onReceive(ChatPrefill.shared.$text) { words in
            guard let words else { return }
            ChatPrefill.shared.text = nil
            input = words
            inputFocused = true
        }
        // A result on Today opened «in the chat»: the conversation it came from.
        .onReceive(ChatPrefill.shared.$conversation) { id in
            guard let id else { return }
            ChatPrefill.shared.conversation = nil
            Task { await store.openRequested(api: state.api, id: id) }
        }
        // نوقف صوت ساندي عند مغادرة الشاشة.
        .onDisappear { speech.stopSpeaking() }
        // Read aloud turned off in the history sheet: what she is saying stops now.
        .onChange(of: voiceReplies) { _, on in if !on { speech.stopSpeaking() } }
        .sheet(item: $selecting) { m in
            SelectTextSheet(text: m.text).environmentObject(lang)
        }
        .onAppear {
            store.userName = state.onboarding.preferredName.isEmpty ? state.onboarding.name
                                                                   : state.onboarding.preferredName
        }
        .sheet(isPresented: $showHistory) {
            ChatHistorySheet(store: store)
                .environmentObject(state).environmentObject(lang)
        }
        // شاشة المكالمة الصوتية الحيّة (جيميني لايف — محرّكها الخاص).
        .sheet(isPresented: $showLive) {
            LiveVoiceView()
                .environmentObject(state)
                .environmentObject(lang)
                .environment(\.layoutDirection, lang.lang.layoutDirection)
        }
    }

    // MARK: - قائمة الرسائل

    private var messageList: some View {
        ScrollViewReader { proxy in
            ScrollView {
                // Lazy: a long thread builds only the rows on screen.
                LazyVStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    if store.messages.count >= 2 { OneTimeTip(tip: MessageActionsTip()) }
                    ForEach(store.messages) { m in
                        messageRow(m)
                            // حيوية: كل فقاعة تظهر بتكبير لطيف + تلاشٍ.
                            .transition(
                                .scale(scale: 0.85, anchor: .bottom)
                                    .combined(with: .opacity)
                            )
                    }

                    // حيوية: مؤشّر "ساندي تكتب…" بنقاط متحرّكة أثناء الانتظار.
                    if store.sending {
                        TypingIndicator(activity: store.activity)
                            .transition(.scale(scale: 0.85, anchor: .bottomLeading).combined(with: .opacity))
                    }

                    // خطأ دافئ بصوت ساندي بدل فقاعة حمراء.
                    if !store.errorMessage.isEmpty {
                        SandyNotice(store.errorMessage, kind: .gentleWarning)
                            .transition(.opacity)
                    }

                    // The very end of the chat, whatever is last: where «to the bottom» goes.
                    Color.clear.frame(height: 1).id(Self.bottomID)
                }
                .padding(Theme.Spacing.md)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Pulling down fetches what was written here meanwhile (her lines from a job, a fill).
            .pullToRefresh { await store.refresh(api: state.api) }
            // إصلاح (1): سحب القائمة يخفي الكيبورد بسلاسة.
            .scrollDismissesKeyboard(.interactively)
            // The keyboard coming and going resizes the list: what was at its bottom stays there.
            .defaultScrollAnchor(.bottom, for: .sizeChanges)
            .onScrollGeometryChange(for: Bool.self) { g in
                g.visibleRect.maxY >= g.contentSize.height - Self.bottomSlack
            } action: { _, bottom in
                atBottom = bottom
            }
            // 11 Dec: the last message stayed under the keyboard, and once it closed half the
            // screen was empty. At the bottom when it moves, the chat is put at the bottom again
            // once it has (and after it closes also when the list was left past its end).
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
                keepBottom = atBottom
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in
                keepBottom = atBottom
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardDidShowNotification)) { _ in
                if keepBottom { scrollToBottom(proxy) }
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardDidHideNotification)) { _ in
                if keepBottom || atBottom { scrollToBottom(proxy) }
            }
            // حيوية: حركة نابضة عند تغيّر عدد الرسائل أو ظهور مؤشّر الكتابة.
            .animation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced, value: store.messages.count)
            .animation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced, value: store.sending)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.errorMessage)
            // إصلاح (1): نقر بأي مكان بالخلفية/القائمة يخفي الكيبورد.
            .contentShape(Rectangle())
            .onTapGesture { dismissKeyboard() }
            // A line of his goes to the end; what else arrives only while he is there, so a
            // refresh while he reads further up never yanks the list down under his finger.
            .onChange(of: store.messages.count) {
                if atBottom || store.messages.last?.role == "user" { scrollToBottom(proxy) }
            }
            // Another conversation opened: it shows from its end.
            .onChange(of: store.currentID) { scrollToBottom(proxy) }
            // Keep the streaming bubble in view as it grows. No animation: this
            // fires per chunk, and stacked springs would lag behind the text.
            .onChange(of: store.messages.last?.text) {
                if !store.sending, atBottom {
                    proxy.scrollTo(Self.bottomID, anchor: .bottom)
                }
            }
            .onChange(of: store.sending) { _, isSending in
                // ننزل لمؤشّر الكتابة لما يظهر.
                if isSending { scrollToBottom(proxy) }
            }
        }
    }

    /// ينزّل العرض لآخر عنصر (مؤشّر الكتابة لو شغّال، وإلا آخر رسالة).
    private func scrollToBottom(_ proxy: ScrollViewProxy) {
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced) {
            proxy.scrollTo(Self.bottomID, anchor: .bottom)
        }
    }

    // MARK: - شريط الإدخال

    private var inputBar: some View {
        VStack(spacing: Theme.Spacing.xs) {
            if store.editingLast { editBanner }
            if !composer.items.isEmpty { AttachmentStrip(composer: composer) }
            inputRow
        }
        .padding(Theme.Spacing.md)
        // شريط إدخال زجاجي مموّه مع خيط أزرق رفيع فوقه.
        .background(
            Rectangle()
                .fill(.ultraThinMaterial)
                .ignoresSafeArea(edges: .bottom)
                .overlay(alignment: .top) {
                    Rectangle().fill(Theme.Colors.accent.opacity(0.18)).frame(height: 1)
                }
        )
    }

    private var editBanner: some View {
        HStack {
            Label(lang.s("chat.editing"), systemImage: "pencil")
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            Spacer()
            Button(lang.s("chat.cancelEdit")) {
                store.editingLast = false
                input = ""
            }
            .font(Theme.Typography.caption)
            .foregroundColor(Theme.Colors.accent)
        }
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
            AttachButton(composer: composer)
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

    /// Copy, share and pick text on every message; write the last reply again; edit the
    /// last line of yours.
    @ViewBuilder
    private func menu(for m: ChatMessage) -> some View {
        Button { UIPasteboard.general.string = words(m) } label: {
            Label(lang.s("chat.copy"), systemImage: "doc.on.doc")
        }
        ShareLink(item: words(m)) { Label(lang.s("chat.share"), systemImage: "square.and.arrow.up") }
        Button { selecting = SelectableMessage(text: words(m)) } label: {
            Label(lang.s("chat.selectText"), systemImage: "selection.pin.in.out")
        }
        if !store.replying, !store.stopping, m.role == "sandy", m.id == store.messages.last?.id {
            Button { regenerate() } label: {
                Label(lang.s("chat.regenerate"), systemImage: "arrow.clockwise")
            }
        }
        if !store.replying, !store.stopping, m.role == "user",
           m.id == store.messages.last(where: { $0.role == "user" })?.id {
            Button {
                sentEcho = nil              // the line he edits is no echo
                input = m.text
                store.editingLast = true
                inputFocused = true
            } label: {
                Label(lang.s("chat.editMessage"), systemImage: "pencil")
            }
        }
    }

    /// A message as it reads: Sandy's without its Markdown marks, his as he typed it.
    private func words(_ m: ChatMessage) -> String {
        m.role == "user" ? m.text : ChatMarkdown.plain(m.text)
    }

    /// One message: its bubble with the long-press menu, and «أعد المحاولة» under a failed one.
    @ViewBuilder
    private func messageRow(_ m: ChatMessage) -> some View {
        // Equatable row: a streamed chunk re-renders only the growing bubble.
        ChatBubbleRow(isUser: m.role == "user", text: m.role == "user" ? m.text : m.parts.shownText(m.text),
                      failed: m.failed, attachments: m.attachments,
                      liveJob: m.liveJob, boards: m.boards, job: m.job)
            .equatable()
            .contextMenu { menu(for: m) }
            .accessibilityAction(named: lang.s("chat.copy")) { UIPasteboard.general.string = words(m) }
            .id(m.id)
        if m.role == "sandy", !m.parts.isEmpty {
            // Under the words, in line with them (past the avatar).
            ChatPartsView(parts: m.parts, text: m.text, enabled: !store.replying && !store.stopping) { part in
                if case .send = part { speech.stopSpeaking() }
                speak { await store.act(api: state.api, part, on: m.id) }
            }
            .padding(.leading, ChatMetrics.avatar + Theme.Spacing.sm)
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

    /// Under a line that did not go through.
    private func retryButton(_ m: ChatMessage) -> some View {
        HStack {
            Spacer()
            Button {
                speak { await store.retry(api: state.api, m) }
            } label: {
                Label(lang.s("chat.retry"), systemImage: "arrow.clockwise")
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
            }
            .buttonStyle(.plain)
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
            if voiceReplies, let reply {
                let wav = try? await state.api.synthesizeVoice(text: reply)
                speech.playReply(wav: wav, fallbackText: reply, localeID: voiceLocaleID)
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
                    .sandyGlow(canSend)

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
    private func dismissKeyboard() {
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
        let attachments = composer.ready
        guard !text.isEmpty || !attachments.isEmpty, !store.sending, !composer.busy else {
            input = ""
            return
        }

        clearField(sent: text, dictating: dictating)
        composer.clear()
        speech.stopSpeaking()               // لو عم تقرأ رد قديم، تسكت

        // ساندي تقرأ ردها بصوت جيميني الحقيقي (لو السمّاعة شغّالة).
        if store.editingLast {
            store.editingLast = false
            speak { await store.editLast(api: state.api, to: text) }
        } else {
            speak { await store.send(api: state.api, text: text, attachments: attachments) }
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

    /// The chat's end, for scrolling to it.
    private static let bottomID = "sandy-chat-bottom"
    /// How near the end still counts as at the bottom.
    private static let bottomSlack: CGFloat = 80
}

// MARK: - صف الرسالة (فقاعة)

/// Layout constants shared by the chat rows and input bar.
private enum ChatMetrics {
    /// Round buttons in the input bar (live call, send).
    static let control: CGFloat = 40
    static let avatar: CGFloat = 28
    /// Minimum empty space beside a bubble, so it never spans the full width.
    static let bubbleGutter: CGFloat = 40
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

/// One bubble. Equatable on its inputs so SwiftUI skips unchanged rows while a
/// reply streams into the last one.
private struct ChatBubbleRow: View, Equatable {
    let isUser: Bool
    let text: String
    var failed = false
    var attachments: [ChatAttachment] = []
    /// A fill the reply named: «خليني أشوف» under it, the app's own button.
    var liveJob: String?
    /// The pages the reply made or changed: «open the page» under it.
    var boards: [ChatBoardLink] = []
    /// Background work the reply started: its line under it.
    var job: String?

    var body: some View {
        if isUser {
            HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
                Spacer(minLength: ChatMetrics.bubbleGutter)
                content
            }
        } else {
            // Sandy's reply has no bubble: the whole width, so tables and code have room.
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                SandyAvatar(size: ChatMetrics.avatar, mood: .happy)
                content.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// Photos and drawn images, then documents, then the words.
    private var content: some View {
        VStack(alignment: isUser ? .trailing : .leading, spacing: Theme.Spacing.xs) {
            ForEach(attachments.filter(\.isImage)) { AttachmentPicture(attachment: $0) }
            ForEach(attachments.filter { !$0.isImage }) { AttachmentFileChip(attachment: $0) }
            if !text.isEmpty { bubble }
            if let liveJob, !isUser {
                Button {
                    DeepLinkRouter.shared.ask(.browserLive(liveJob))
                } label: {
                    Label(LanguageManager.shared.s("chat.watchFill"), systemImage: "eye")
                        .font(Theme.Typography.caption.weight(.semibold))
                }
                .buttonStyle(.bordered)
            }
            if let job, !isUser { JobCard(id: job) }
            if !isUser {
                ForEach(boards, id: \.id) { page in
                    Button {
                        DeepLinkRouter.shared.ask(.board(page.id))
                    } label: {
                        Label(LanguageManager.shared.s("chat.openPage"), systemImage: "rectangle.grid.1x2")
                            .font(Theme.Typography.caption.weight(.semibold))
                    }
                    .buttonStyle(.bordered)
                    .accessibilityHint(page.title)
                }
            }
        }
    }

    @ViewBuilder
    private var bubble: some View {
        if isUser { userBubble } else { reply }
    }

    /// Sandy's words, read from their Markdown (links tappable: a site to sign in to,
    /// «Sandy's browser», a source).
    private var reply: some View {
        MarkdownText(text: text)
            .padding(.top, 2)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(LanguageManager.shared.s("a11y.fromSandy"))
            .accessibilityHint(LanguageManager.shared.s("a11y.messageHint"))
    }

    private var userBubble: some View {
        Text(AttributedString(text))
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.primaryText)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(Theme.Spacing.md)
            .liquidGlass(cornerRadius: Theme.Radius.bubble, tint: 0.28)
            .overlay {
                if failed {
                    RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                        .stroke(Theme.Colors.warn, lineWidth: 1.5)
                }
            }
            .overlay(alignment: .bottomLeading) {
                if failed {
                    Image(systemName: "exclamationmark.circle.fill")
                        .foregroundColor(Theme.Colors.warn)
                        .offset(x: -6, y: 6)
                        .accessibilityHidden(true)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(LanguageManager.shared.s("a11y.fromYou")
                                + LanguageManager.shared.s("common.listSeparator") + text)
            .accessibilityValue(failed ? LanguageManager.shared.s("a11y.failed") : "")
            .accessibilityHint(LanguageManager.shared.s("a11y.messageHint"))
    }
}

/// A message opened so part of it can be picked and copied.
private struct SelectableMessage: Identifiable {
    let id = UUID()
    let text: String
}

private struct SelectTextSheet: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String

    var body: some View {
        SandySheet(title: lang.s("chat.selectText"), scrolls: false) {
            SelectableText(text: text)
                .padding(Theme.Spacing.md)
        }
    }
}

/// A chat's new name, in a bubble.
private struct RenameCard: View {
    @EnvironmentObject var lang: LanguageManager
    let title: String
    let dismiss: () -> Void
    let save: (String) -> Void
    @State private var text = ""
    @FocusState private var typing: Bool

    private var name: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(lang.s("chat.renameTitle"))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
            TextField(lang.s("chat.renamePlaceholder"), text: $text)
                .focused($typing)
                .submitLabel(.done)
                .onSubmit(done)
                .sheetField()
            BubbleActions(title: lang.s("common.save"), enabled: !name.isEmpty, cancel: dismiss, run: done)
        }
        .onAppear {
            text = title
            typing = true
        }
    }

    private func done() {
        guard !name.isEmpty else { return }
        save(name)
        Haptics.play(.success)
        dismiss()
    }
}

/// Read-only text where any part can be selected (SwiftUI's own selection takes all of it).
private struct SelectableText: UIViewRepresentable {
    let text: String

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.isSelectable = true
        view.backgroundColor = .clear
        view.font = UIFont.preferredFont(forTextStyle: .body)
        view.adjustsFontForContentSizeCategory = true
        view.textColor = UIColor(Theme.Colors.primaryText)
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        view.text = text
    }
}

// MARK: - ورقة سجل المحادثات (قائمة + بحث + جديد)

private struct ChatHistorySheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: ChatStore

    @State private var query = ""
    @State private var hits: [ConversationHit] = []
    @State private var searchTask: Task<Void, Never>?
    /// The chat being renamed, in a bubble.
    @State private var renameTarget: ConversationMeta?
    /// Her replies read aloud: a setting changed once a month, so it lives here, not on the chat.
    @AppStorage("sandy_voice_replies") private var voiceReplies = true

    var body: some View {
        SandySheet(title: lang.s("chat.history"),
                   action: SheetAction(title: lang.s("chat.new"), symbol: "square.and.pencil") {
                       store.startNew(api: state.api)
                       dismiss()
                   },
                   detents: [.large], scrolls: false) {
            VStack(spacing: Theme.Spacing.sm) {
                Toggle(isOn: $voiceReplies) {
                    Label(lang.s("chat.readAloud"), systemImage: voiceReplies ? "speaker.wave.2" : "speaker.slash")
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.primaryText)
                }
                .tint(Theme.Colors.accent)
                .sheetField()
                HStack(spacing: Theme.Spacing.sm) {
                    Image(systemName: "magnifyingglass")
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .accessibilityHidden(true)
                    TextField(lang.s("chat.searchPlaceholder"), text: $query)
                        .submitLabel(.search)
                    if !query.isEmpty {
                        Button { query = "" } label: {
                            Image(systemName: "xmark.circle.fill")
                                .foregroundColor(Theme.Colors.tertiaryText)
                                .frame(minWidth: 44, minHeight: 44)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(lang.s("common.clear"))
                    }
                }
                .sheetField()
            }
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.top, Theme.Spacing.sm)
            content
        }
        .onChange(of: query) { scheduleSearch() }
        .task { await store.loadList(api: state.api) }
        .bubble(item: $renameTarget) { c, close in
            RenameCard(title: c.title, dismiss: close) { name in
                Task { await store.rename(api: state.api, id: c.id, title: name) }
            }
        }
        // The sheet covers the tabs' undo bar, so it shows its own.
        .undoOverlay(bottom: Theme.Spacing.md)
    }

    private func beginRename(_ c: ConversationMeta) {
        renameTarget = c
    }

    @ViewBuilder
    private var content: some View {
        if query.trimmingCharacters(in: .whitespaces).isEmpty {
            if store.conversations.isEmpty {
                emptyView
            } else {
                List {
                    ForEach(grouped, id: \.0) { bucket, convs in
                        Section(lang.s("chat.\(bucket)")) {
                            ForEach(convs) { c in
                                Button { open(c.id) } label: { row(c.title, sub: "") }
                                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                        Button(role: .destructive) {
                                            Task { await store.delete(api: state.api, id: c.id) }
                                        } label: { Label(lang.s("chat.delete"), systemImage: "trash") }
                                    }
                                    .swipeActions(edge: .leading) {
                                        Button { beginRename(c) } label: {
                                            Label(lang.s("chat.rename"), systemImage: "pencil")
                                        }
                                        .tint(Theme.Colors.accent)
                                    }
                                    .contextMenu {
                                        Button { beginRename(c) } label: {
                                            Label(lang.s("chat.rename"), systemImage: "pencil")
                                        }
                                        Button(role: .destructive) {
                                            Task { await store.delete(api: state.api, id: c.id) }
                                        } label: { Label(lang.s("chat.delete"), systemImage: "trash") }
                                    }
                            }
                        }
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }
        } else {
            List {
                ForEach(hits) { h in
                    Button { open(h.id) } label: { row(h.title, sub: h.snippet) }
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
        }
    }

    private var emptyView: some View {
        VStack(spacing: Theme.Spacing.lg) {
            Image(systemName: "bubble.left.and.bubble.right")
                .scaledFont(Theme.Icon.xl, relativeTo: .largeTitle)
                .foregroundColor(Theme.Colors.tertiaryText)
            Text(lang.s("chat.historyEmpty"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func row(_ title: String, sub: String) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(title.isEmpty ? lang.s("chat.untitled") : title)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
            if !sub.isEmpty {
                Text(sub)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
    }

    private func open(_ id: String) {
        Task {
            await store.open(api: state.api, id: id)
            dismiss()
        }
    }

    private func scheduleSearch() {
        searchTask?.cancel()
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { hits = []; return }
        searchTask = Task {
            // مهلة صغيرة (debounce) حتى ما نبحث كل حرف.
            try? await Task.sleep(nanoseconds: 250_000_000)
            if Task.isCancelled { return }
            if let r = try? await state.api.searchConversations(q: q) { hits = r }
        }
    }

    /// المحادثات مجمّعة زمنيًا (اليوم/أمس/الأسبوع/أقدم)، فاضي تُحذف، والترتيب محفوظ.
    private var grouped: [(String, [ConversationMeta])] {
        let order = ["today", "yesterday", "week", "older"]
        var map: [String: [ConversationMeta]] = [:]
        for c in store.conversations {
            map[bucket(c.updatedAt), default: []].append(c)
        }
        return order.compactMap { key in
            guard let convs = map[key], !convs.isEmpty else { return nil }
            return (key, convs)
        }
    }

    private func bucket(_ iso: String) -> String {
        guard let d = parseISO(iso) else { return "older" }
        let cal = Calendar.current
        if cal.isDateInToday(d) { return "today" }
        if cal.isDateInYesterday(d) { return "yesterday" }
        if let days = cal.dateComponents([.day], from: d, to: Date()).day, days < 7 { return "week" }
        return "older"
    }

    // Built once: `grouped` parses every row's date on each render, and a
    // formatter per call made opening the history sheet visibly slower.
    private static let isoFractional: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()
    private static let isoPlain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    private func parseISO(_ iso: String) -> Date? {
        Self.isoFractional.date(from: iso) ?? Self.isoPlain.date(from: iso)
    }
}

// MARK: - مؤشّر "ساندي تكتب…" بنقاط متحرّكة

/// فقاعة صغيرة بنفس ستايل فقاعة ساندي، فيها ثلاث نقاط تنبض بالتتابع —
/// تعطي إحساس إن ساندي تفكّر/تكتب أثناء الانتظار (الردود تاخذ ثواني).
private struct TypingIndicator: View {
    @EnvironmentObject var lang: LanguageManager
    /// What she is doing, shown beside the dots while a tool runs.
    var activity = ""
    /// A long wait: after a few seconds her short lines take the dots' place.
    @State private var long = false

    var body: some View {
        HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
            SandyAvatar(size: ChatMetrics.avatar, mood: .happy)
            HStack(spacing: 5) {
                if !activity.isEmpty {
                    LoadingDots()
                    Text(activity)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .padding(.leading, 4)
                        .transition(.opacity)
                        .accessibilityAddTraits(.updatesFrequently)
                } else if long {
                    SandyWaiting(compact: true, showsFace: false)
                } else {
                    LoadingDots()
                }
            }
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: activity)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: long)
            .padding(.vertical, Theme.Spacing.md)
            .padding(.horizontal, Theme.Spacing.md)
            .liquidGlass(cornerRadius: Theme.Radius.bubble, tint: 0.06)
            Spacer(minLength: ChatMetrics.bubbleGutter)
        }
        .task {
            try? await Task.sleep(for: .seconds(3))
            long = true
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("chat.typingA11y"))
    }
}
