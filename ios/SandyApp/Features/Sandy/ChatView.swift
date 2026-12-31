import AuthenticationServices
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
/// Before anything is said she stands there with three things to ask for; from then on her face
/// stands beside each of her lines.
struct ChatView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.webAuthenticationSession) var webSignIn

    /// مصدر الحقيقة للمحادثة: الرسائل + الإرسال + الحفظ + سجل السيشنات، مستقل عن
    /// دورة حياة الشاشة (التنقّل بين التبويبات ما يمسح المحادثة، وتُحفظ تلقائيًا): `MainTabView` holds it.
    @ObservedObject var store: ChatStore

    /// Connects a service she offered under a reply.
    @StateObject var services = ConnectionsStore()

    @State var input = ""
    /// عرض ورقة سجل المحادثات.
    @State private var showHistory = false

    /// التحكم بتركيز حقل الإدخال — لإخفاء/إظهار الكيبورد برمجيًا.
    @FocusState var inputFocused: Bool
    /// The line just sent: the field putting it back (dictation committing late) is taken out.
    @State var sentEcho: SentEcho?
    /// Bumped to put a fresh, empty field in place: a send while dictating ends the dictation
    /// with the old field, so nothing it still holds lands in the new one.
    @State var fieldID = 0
    /// The list shows its end (or near it).
    @State private var atBottom = true
    /// It did as the keyboard began to move: it is put at the end again once it has.
    @State private var keepBottom = false

    /// محرّك الصوت — مكالمة حيّة + قراءة ردود الكتابة بصوت ساندي.
    @StateObject var speech = SpeechManager()
    /// A reply that comes after he left the chat is not read aloud.
    @State var onScreen = false
    /// Photos and documents picked for the next message.
    @StateObject var composer = AttachmentComposer()
    /// هل ساندي تقرأ ردود الكتابة بصوت؟ (a switch in the history sheet, kept).
    @AppStorage("sandy_voice_replies") var voiceReplies = true
    /// A message held down: what can be done with it.
    @State var acting: ChatMessage?
    /// A message opened for picking part of its text.
    @State var selecting: SelectableMessage?

    /// لغة التعرّف/الصوت تتبع لغة التطبيق.
    var voiceLocaleID: String { lang.lang == .ar ? "ar-SA" : "en-US" }

    /// النص بعد التنظيف — مصدر وحيد للحقيقة لتعطيل الزر ومنع الإرسال الفاضي.
    var trimmedInput: String {
        input.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// هل يُسمح بالإرسال الآن؟ (مو مرسل حاليًا + في نص فعلي).
    var canSend: Bool {
        !store.sending && !composer.holdsSend && (!trimmedInput.isEmpty || !composer.outgoing.isEmpty)
    }

    var body: some View {
        VStack(spacing: 0) {
            if isEmpty { emptyTalk.transition(.opacity) } else { messageList }
            inputBar
        }
        .animation(Animation.sandy.reduced, value: isEmpty)
        .background(SandyBackground())
        .navigationTitle(lang.s("tabs.sandy"))
        .toolbarTitleDisplayMode(.inlineLarge)
        // No bar over the keyboard: its «تم» sometimes sat on top of the send button (11 Dec).
        // The field has its own button to put the keyboard away while typing.
        .toolbar {
            // سجل المحادثات — السيشنات السابقة + بحث + محادثة جديدة.
            ToolbarItem(placement: .topBarTrailing) {
                Button { showHistory = true } label: { Image(systemName: "clock").cornerButton() }
                    .accessibilityLabel(lang.s("chat.history"))
            }
            AccountButton()
        }
        .task { await store.bootstrap(api: state.api) }
        .task { await RobotVoice.shared.pull(api: state.api) }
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
                await store.lineIsBack(api: state.api)
            }
        }
        // The internet is back: a line written without it goes, inside its window.
        .onReceive(NotificationCenter.default.publisher(for: .sandyBackOnline)) { _ in
            Task { await store.lineIsBack(api: state.api) }
        }
        // An edit ended by opening another conversation takes its line out of the field too.
        .onChange(of: store.editing) { _, line in if line == nil { input = "" } }
        // «احكيلها» on a detail card: the row named in the field, ready for his words.
        .onReceive(ChatPrefill.shared.$text) { words in
            guard let words else { return }
            ChatPrefill.shared.text = nil
            input = words
            inputFocused = true
        }
        // Asked elsewhere (the field on Today, «جرّبها هلأ»): said here, on the conversation that is open.
        .onReceive(ChatPrefill.shared.$line) { words in
            guard let words else { return }
            ChatPrefill.shared.line = nil
            Task {
                await store.bootstrap(api: state.api)
                say(words)
            }
        }
        // A result on Today opened «in the chat»: the conversation it came from.
        .onReceive(ChatPrefill.shared.$conversation) { id in
            guard let id else { return }
            ChatPrefill.shared.conversation = nil
            Task { await store.openRequested(api: state.api, id: id) }
        }
        // نوقف صوت ساندي عند مغادرة الشاشة.
        .onDisappear {
            onScreen = false
            speech.stopSpeaking()
        }
        // Read aloud turned off in the history sheet: what she is saying stops now.
        .onChange(of: voiceReplies) { _, on in if !on { speech.stopSpeaking() } }
        .onChange(of: store.sending) { _, now in SandyLight.shared.show(now ? .thinking : nil, from: .chat) }
        .smallSheet(item: $acting) { m, close in MessageActions(chat: self, message: m, close: close) }
        .sheet(item: $selecting) { m in
            SelectTextSheet(text: m.text).environmentObject(lang)
        }
        .onAppear {
            onScreen = true
            store.userName = state.onboarding.preferredName.isEmpty ? state.onboarding.name
                                                                   : state.onboarding.preferredName
        }
        .navigationDestination(isPresented: $showHistory) { ChatHistoryPage(store: store) }
    }

    // MARK: - قبل أول كلمة

    /// A conversation with nothing in it yet, once it is known which one is open.
    private var isEmpty: Bool {
        store.isReady && store.currentID == nil && store.messages.isEmpty && !store.sending
    }

    /// Her, asking, and three examples: a tap puts one in the field, his to change and send.
    private var emptyTalk: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.md) {
                SandyFigure(size: 220, mood: "curious").accessibilityHidden(true)
                Text(lang.s("chat.empty"))
                    .font(Theme.Typography.heading)
                    .foregroundColor(Theme.Colors.eye)
                    .accessibilityAddTraits(.isHeader)
                SandyCard {
                    ForEach(Array(zip(["bell", "creditcard", "magnifyingglass"], lang.list("chat.starts"))),
                            id: \.1) { icon, words in
                        Button {
                            input = words
                            inputFocused = true
                        } label: { SandyRow(icon: icon, title: words) }
                    }
                }
                .buttonStyle(.row)
                if !store.errorMessage.isEmpty { SandyNotice(store.errorMessage, kind: .gentleWarning) }
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.md)
        }
        .scrollBounceBehavior(.basedOnSize)
        .scrollDismissesKeyboard(.interactively)
        .onTapGesture { dismissKeyboard() }
    }

    // MARK: - قائمة الرسائل

    private var messageList: some View {
        ScrollViewReader { proxy in
            ScrollView {
                // Lazy: a long thread builds only the rows on screen.
                LazyVStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                    // A long thread comes a page at a time: the one before goes above.
                    if store.olderFrom != nil {
                        Button(lang.s("chat.olderLines")) { Task { await store.loadOlderLines(api: state.api) } }
                            .buttonStyle(.sandyLink)
                    }
                    if store.messages.count >= 2 { OneTimeTip(tip: MessageActionsTip()) }
                    ForEach(store.messages) { m in
                        messageRow(m)
                            // حيوية: كل رسالة تطلع من تحت بلطف.
                            .transition(.move(edge: .bottom).combined(with: .opacity))
                    }

                    // شو عم تعمل ساندي أثناء الانتظار.
                    if store.sending {
                        TypingIndicator(activity: store.activity)
                            .transition(.opacity)
                    }

                    // خطأ دافئ بصوت ساندي بدل فقاعة حمراء.
                    if !store.errorMessage.isEmpty {
                        SandyNotice(store.errorMessage, kind: .gentleWarning)
                            .transition(.opacity)
                    }

                    // The very end of the chat, whatever is last: where «to the bottom» goes.
                    Color.clear.frame(height: 1).id(Self.bottomID)
                }
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.vertical, Theme.Spacing.md)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Pulling down fetches what was written here meanwhile (her lines from a job, a fill).
            .pullToRefresh { _ = await store.refresh(api: state.api) }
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
            .animation(Animation.sandy.reduced, value: store.messages.count)
            .animation(Animation.sandy.reduced, value: store.sending)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.errorMessage)
            // إصلاح (1): نقر بأي مكان بالخلفية/القائمة يخفي الكيبورد.
            .contentShape(Rectangle())
            .onTapGesture { dismissKeyboard() }
            // A line of his goes to the end; what else arrives only while he is there, so a
            // refresh while he reads further up never yanks the list down under his finger.
            // By the last line, not the count: older lines put above it are no new line.
            .onChange(of: store.messages.last?.id) {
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
        withAnimation(Animation.sandy.reduced) {
            proxy.scrollTo(Self.bottomID, anchor: .bottom)
        }
    }

    /// The chat's end, for scrolling to it.
    private static let bottomID = "sandy-chat-bottom"
    /// How near the end still counts as at the bottom.
    private static let bottomSlack: CGFloat = 80
}
