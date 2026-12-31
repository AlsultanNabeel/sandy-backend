import SwiftUI

/// يملك المحادثة الحالية + سجل السيشنات. الإرسال يجري في مهمة يملكها الستور
/// (محصّنة ضد إلغاء الإيماءة)، وكل تبادل يُحفظ تلقائيًا بالباك-إند. المرحلة (أ):
/// محادثات متعددة + حفظ + سجل + بحث نصي؛ المرحلة (ب) تضيف التلخيص والاسترجاع.
@MainActor
final class ChatStore: ObservableObject {
    @Published var messages: [ChatMessage] = []
    @Published var sending = false
    /// From send until the reply is complete (`sending` ends at the first word): the stop button.
    @Published var replying = false
    /// From «stop» until the server has it: the stopped turn may still be running and save last,
    /// so «write it again» and «edit» wait.
    @Published private(set) var stopping = false
    /// What Sandy is doing right now («عم ضيف للقائمة…»), empty while she only talks.
    @Published var activity = ""
    /// Each of her live lines stays long enough to be read (`StepPacer`).
    private let pacer = StepPacer()
    @Published var errorMessage = ""
    @Published var conversations: [ConversationMeta] = []
    /// nil = محادثة جديدة "كسولة": معرّفها بيتولّد محليًا مع أول رسالة، والخادم
    /// بينشئها مع أول طلب بيحملها (بلا محادثات فاضية وبلا رحلة إنشاء منفصلة).
    @Published var currentID: String?
    /// The line of his the field holds, being edited; sending replaces it and all that came after
    /// it. It is this conversation's: another one opened, or a new one, ends it (it used to go
    /// along and drop the other conversation's last line, or the message itself in an empty one).
    @Published var editing: UUID?
    /// The conversation on screen goes back further than the lines shown: what to pass as
    /// `before` for the page above them («رسائل أقدم»). The server sends a long thread a page
    /// at a time.
    @Published var olderFrom: Int?
    var loadingOlderLines = false

    var sendTask: Task<String?, Never>?
    /// Bumped per send. A superseded send's cleanup must not clear `sending`
    /// for the send that replaced it.
    var sendGeneration = 0

    /// Bumped when a conversation is opened or begun, or a line sent: one still loading then is
    /// no longer wanted (it took the place of what he had begun to write).
    var opening = 0

    /// Which account this store is showing. `UserDefaults` is one store for the
    /// whole device, so a bare `"sandy_current_conv"` is the *previous*
    /// account's conversation id sitting there when the next one signs in. It
    /// never leaked a message — the server scopes conversations and would
    /// refuse the read — but it did decide whether the new account's latest
    /// conversation opened on its own, from an id that was not theirs.
    var userScope = ""
    var currentKey: String { "sandy_current_conv." + userScope }

    /// A conversation asked for from elsewhere while the chat was still opening.
    var requested: String?
    /// The chat is opening on its last conversation: whoever else waits for it waits for this one.
    var starting: Task<Void, Never>?
    /// It has opened: with no conversation in it, there is none yet today.
    @Published var isReady = false
    var loadingOlder = false
    /// A fill asked from this conversation was open at the last look: the chat looks again every
    /// few seconds while it is, and once it closes what it said last is fetched once more.
    @Published var followingFill = false
    /// The one more look a fill that just closed is given (`followFills`).
    var closingLook = false
    /// The clock, so tests can age a line written offline past `sendsItselfWithin`.
    var now: () -> Date = Date.init
    /// A pass over the lines written offline is running (`lineIsBack`).
    var sendingWaiting = false

    /// What the error line calls the user (their preferred name), set by the chat screen.
    var userName = ""
    private var lastErrorVariant = -1
    /// The server's word that the old reply's writes stayed (taking them back would pass his
    /// tables' limits): shown once the new reply is in, never dropped in silence.
    var rewindKept = ""
    /// The reply streaming now, so «إيقاف» can keep what already arrived.
    private var streamingID: UUID?
    private var streamingCid: String?
    private var streamingCmid: String?

    /// يرسل، يخزّن السؤال والرد، ويرجّع رد ساندي (ليقرأه الـView بالصوت).
    /// `appendUser: false` answers the line already last (regenerate); with `resendID` that
    /// line is sent again as the message it was («أعد المحاولة»).
    /// `picks`: those of the attachments not on the server yet; they go up first (`takeUp`).
    func send(api: APIClient, text: String, attachments: [ChatAttachment] = [], picks: [WaitingPick] = [],
              appendUser: Bool = true, resendID: String? = nil) async -> String? {
        sendTask?.cancel()
        sendGeneration += 1
        opening += 1
        let generation = sendGeneration
        // مفتاح الرسالة: نفسه بكل محاولة، فالخادم ما بيشغّل الدور مرتين.
        let clientMsgID = resendID ?? ClientID.make()
        // A line answered again is in the conversation already, under its first id.
        let savesUser = appendUser || (resendID != nil && resendID == messages.last { $0.role == "user" }?.clientMsgId)
        if appendUser {
            messages.append(ChatMessage(role: "user", text: text, attachments: attachments,
                                        picks: picks, clientMsgId: clientMsgID))
        }
        let userLine = messages.last { $0.role == "user" }
        let userLineID = userLine?.id
        sending = true
        replying = true
        errorMessage = ""
        Haptics.play(.send)
        let cid = conversationForSend()
        // No bubble of this reply yet: one kept from the reply before would be what «stop» saves.
        streamingID = nil
        streamingCid = cid
        streamingCmid = clientMsgID
        let t = Task { @MainActor () -> String? in
            defer { endSend(generation) }
            // The attachments the line has, a regenerate's too, all of them up by now.
            guard let attachments = await takeUp(api, userLine, cid: cid, clientMsgID: clientMsgID) else { return nil }
            // حفظ رسالة المستخدم وتشغيل ساندي مستقلّان — /api/agent بياخد نص
            // الرسالة من الطلب نفسه، مش من القاعدة، فما داعي ننتظر الحفظ. مهمة
            // منفصلة: الرسالة بتنحفظ حتى لو الإرسال اتلغى أو فشل.
            let saveUser = Task {
                // Sent again under its id, the server keeps the line once.
                if savesUser {
                    try? await api.appendMessage(cid: cid, role: "user", text: text, attachments: attachments,
                                                 clientMsgId: clientMsgID)
                }
            }
            // By id, not index: `messages` can be replaced mid-stream (new
            // chat, another conversation opened), and a stored index then
            // points past the end — a crash on the next chunk.
            var sandyID: UUID?
            // أطول نص وصل بأي محاولة — لو فشلت كل المحاولات بنحتفظ فيه بدل ما نمسحه.
            var bestPartial = ""
            // What is shown of it, at most fifteen times a second: each step reads the whole reply again.
            let chunks = ChunkPacer { [weak self] partial in
                guard let self, generation == self.sendGeneration else { return }
                sandyID = self.showPartial(partial, in: sandyID, cid: cid)
            }
            defer { chunks.stop() }
            do {
                let result: ChatReply
                do {
                    result = try await Self.withConnectionRetry(onRetry: {
                        // المحاولة الجديدة بتبدأ الرد من أوله: نشيل الفقاعة
                        // الجزئية ونرجّع مؤشّر الكتابة، فما يتكرّر النص.
                        chunks.stop()
                        if let id = sandyID { self.messages.removeAll { $0.id == id } }
                        sandyID = nil
                        if generation == self.sendGeneration { self.sending = true }
                    }, {
                        try await stream(api: api, Outgoing(text: text, cid: cid, clientMsgID: clientMsgID,
                                                            attachments: attachments),
                                         generation: generation) { partial in
                            if partial.count > bestPartial.count { bestPartial = partial }
                            chunks.take(partial)
                        }
                    })
                    chunks.stop()
                    Self.heard(result, api: api)
                } catch let e as APIError where e.kind == .connection && !bestPartial.isEmpty
                            && generation == sendGeneration {
                    // كل المحاولات انقطعت بس وصل جزء من الرد: نحتفظ فيه، ومبيّن إنه مقطوع. The
                    // server finished the turn: «أعد المحاولة» brings the whole of it.
                    chunks.stop()
                    var bubble = ChatMessage(role: "sandy", text: bestPartial)
                    bubble.cut = true
                    if let id = sandyID { messages.removeAll { $0.id == id } }
                    messages.append(bubble)
                    throw e
                }
                try Task.checkCancellation()
                showReply(result, in: sandyID)
                replied(result, api: api, cid: cid, clientMsgID: clientMsgID, after: saveUser)
                return result.reply
            } catch {
                if !error.isCancellation {
                    sendFailed(error, api: api, line: userLineID, cid: cid, clientMsgID: clientMsgID)
                }
                return nil
            }
        }
        sendTask = t
        return await t.value
    }

    /// محادثة جديدة: المعرّف منّا (uuid) والخادم بينشئها مع أول رسالة — بلا
    /// رحلة POST قبل أول حرف من الرد.
    private func conversationForSend() -> String {
        if let id = currentID { return id }
        let cid = ClientID.make()
        currentID = cid
        UserDefaults.standard.set(cid, forKey: currentKey)
        return cid
    }

    /// The send of `generation` ended; one that was superseded leaves the newer send's state alone.
    private func endSend(_ generation: Int) {
        guard generation == sendGeneration else { return }
        sending = false
        replying = false
        pacer.stop()
        activity = ""
        streamingID = nil
    }

    /// The reply so far into its bubble, the first piece making it; returns the bubble's id.
    private func showPartial(_ partial: String, in sandyID: UUID?, cid: String) -> UUID? {
        if let id = sandyID, let idx = messages.firstIndex(where: { $0.id == id }) {
            messages[idx].text = partial
            return id
        }
        guard sandyID == nil else { return sandyID }
        sending = false
        let bubble = ChatMessage(role: "sandy", text: partial)
        streamingID = bubble.id
        streamingCid = cid
        messages.append(bubble)
        return bubble.id
    }

    /// What one send carries to the server, the same on each try.
    private struct Outgoing {
        let text: String
        let cid: String
        let clientMsgID: String
        let attachments: [ChatAttachment]
    }

    /// One try of the turn. نمرّر سيشن المحادثة فتتذكّرها ساندي مستقلة عن باقي محادثاتك.
    /// أول قطعة توصل تستبدل مؤشّر الكتابة بفقاعة نصّية تكبر تدريجياً —
    /// ردود الأدوات (زي "أضف مهمة") ما فيها قطع، بترجع دفعة وحدة بالنهاية.
    private func stream(api: APIClient, _ out: Outgoing, generation: Int,
                        onPartial: @escaping @MainActor (String) -> Void) async throws -> ChatReply {
        try await api.sendMessageStreaming(out.text, conversationId: out.cid,
                                           clientMsgId: out.clientMsgID,
                                           attachments: out.attachments,
                                           onStep: { [weak self] step, line in
            guard let self, generation == self.sendGeneration else { return }
            self.pacer.say(ChatStep.text(step, line: line)) { [weak self] shown in
                guard let self, generation == self.sendGeneration else { return }
                self.activity = shown
            }
        }, onChunk: { [weak self] partial in
            // Generation as well as cancellation. Cancellation
            // is cooperative and observed at the next check, so
            // between `sendTask?.cancel()` and this closure
            // noticing, a chunk of the old conversation's reply
            // can still arrive — and by then `messages` is the
            // new conversation's. The generation is set
            // synchronously by whoever superseded this send, so
            // it is already false on the very first late chunk.
            guard let self, !Task.isCancelled,
                  generation == self.sendGeneration else { return }
            onPartial(partial)
        })
    }

    /// What a reply says to the rest of the app: the robot's voice, the undo bar, the radio.
    private static func heard(_ result: ChatReply, api: APIClient) {
        RobotVoice.shared.heard(result.robotVoice)
        if let made = result.undoForBar { ChatStep.offerUndo(made, api: api) }
        if let radio = result.radio { RadioPlayer.shared.apply(radio) } else { RadioPlayer.shared.heard() }
    }

    /// The whole reply into its bubble, or a new bubble when none was streamed.
    private func showReply(_ result: ChatReply, in sandyID: UUID?) {
        if let id = sandyID, let idx = messages.firstIndex(where: { $0.id == id }) {
            messages[idx].take(result)
        } else if sandyID == nil {
            var bubble = ChatMessage(role: "sandy", text: "")
            bubble.take(result)
            messages.append(bubble)
        }
    }

    /// A reply is in: it is saved after his line, the list and the other tabs are told.
    private func replied(_ result: ChatReply, api: APIClient, cid: String, clientMsgID: String,
                         after saveUser: Task<Void, Never>) {
        // A fill began with this reply: the chat follows it until it closes.
        if result.liveJob != nil { followingFill = true }
        forgetUnsent(api, clientMsgID)
        saveLines(api, id: cid)
        // حفظ الرد وتحديث القائمة بالخلفية — الرد ظاهر، وصوت ساندي ما
        // بيستنّاهم. بالترتيب: رسالة المستخدم قبل الرد (منها العنوان).
        Task {
            _ = await saveUser.value
            try? await api.appendMessage(cid: cid, role: "sandy", text: result.reply,
                                         attachments: result.made,
                                         clientMsgId: clientMsgID, liveJob: result.liveJob,
                                         boards: result.boards, parts: result.parts)
            await self.loadList(api: api)
        }
        Announce.say(String(format: LanguageManager.shared.s("a11y.replyArrived"), result.reply))
        // A reply may have added or changed things the other tabs show.
        NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
        ReviewPrompter.shared.noteReply()
    }

    /// A send that failed: the line itself is marked, with «أعد المحاولة» on it, and said. One that
    /// found no internet, with nothing of its reply come, waits for it (`waitOffline`).
    func sendFailed(_ error: Error, api: APIClient, line userLineID: UUID?, cid: String,
                    clientMsgID: String) {
        if let id = userLineID, let idx = messages.firstIndex(where: { $0.id == id }) {
            messages[idx].failed = true
            messages[idx].failedSend = clientMsgID
            keepOrForget(api, error, at: idx, cid: cid, clientMsgID: clientMsgID)
        }
        // One that goes by itself says so on the line: no «send it again» under it.
        let waits = messages.first { $0.id == userLineID }.map { $0.offlineSince != nil && !asksFirst($0) } ?? false
        errorMessage = waits ? "" : errorLine(error)
        ReviewPrompter.shared.noteError()
        Announce.say(waits ? LanguageManager.shared.s("chat.offline.waiting") : errorMessage)
        Haptics.play(.failure)
    }

    /// What the server said when it refused (a limit, a turn still going), or that the reply was
    /// cut; when it could not be reached, or said nothing, one of her own lines.
    func errorLine(_ error: Error) -> String {
        guard let refused = error as? APIError, refused.kind == .server,
              let code = refused.code, code != "internal_error" else {
            return messages.last?.cut == true ? L10nErrors.s("replyCut") : nextErrorLine()
        }
        return refused.message
    }

    /// One of the error lines, in Sandy's voice with the user's name, never the same twice in a row.
    private func nextErrorLine() -> String {
        let lang = LanguageManager.shared
        let lines = lang.list("chat.sendErrors")
        guard !lines.isEmpty else { return "" }
        var pick = Int.random(in: 0..<lines.count)
        if lines.count > 1 && pick == lastErrorVariant { pick = (pick + 1) % lines.count }
        lastErrorVariant = pick
        let name = userName.isEmpty ? lang.s("chat.friend") : userName
        return String(format: lines[pick], name)
    }

    /// «إيقاف»: the reply stops where it is; what arrived stays, here and in the history.
    /// `leaving`: he went to another conversation; a line whose photo was still going up goes by
    /// itself when he is back, where «stop» makes it ask.
    func stop(api: APIClient, leaving: Bool = false) {
        sendTask?.cancel()
        sendGeneration += 1
        sending = false
        replying = false
        pacer.stop()
        activity = ""
        guard let cid = streamingCid, let cmid = streamingCmid else { return }
        // Its photo was still going up: there is no turn on the server to stop.
        if stoppedGoingUp(api, cid: cid, clientMsgID: cmid, leaving: leaving) { return }
        let partial = streamingID.flatMap { id in messages.first { $0.id == id }?.text } ?? ""
        streamingID = nil
        streamingCmid = nil
        if !partial.isEmpty { saveLines(api, id: cid) }
        stopping = true
        Task {
            // Sandy is told it was cut here, and the turn runs no further tool.
            try? await api.stopReply(conversationId: cid, partial: partial, clientMsgId: cmid)
            self.stopping = false
            if !partial.isEmpty { try? await api.appendMessage(cid: cid, role: "sandy", text: partial,
                                                                   clientMsgId: cmid) }
        }
    }

    /// كم مرة نعيد إرسال رسالة انقطع اتصالها (مش خطأ من الخادم).
    private static let sendRetries = 2

    /// Re-runs `op` on a connection-level failure only (timeout, dropped
    /// connection, stream cut before `done`) — never on what the server said
    /// (4xx/5xx), never on cancellation — with a short backoff. Safe because
    /// the send carries the same `client_msg_id` each time.
    static func withConnectionRetry<T>(onRetry: () -> Void,
                                       _ op: () async throws -> T) async throws -> T {
        var attempt = 0
        while true {
            do {
                return try await op()
            } catch let e as APIError where e.kind == .connection && attempt < sendRetries {
                attempt += 1
                onRetry()
                try await Task.sleep(nanoseconds: UInt64(attempt) * 500_000_000)
            }
        }
    }

    /// مقارنة تقريبية (بادئة التاريخ بتوقيت UTC) — تكفي لسلوك "سيشن اليوم".
    private static let iso = ISO8601DateFormatter()

    func isToday(_ iso: String) -> Bool {
        iso.prefix(10) == Self.iso.string(from: Date()).prefix(10)
    }
}
