import SwiftUI

/// يملك المحادثة الحالية + سجل السيشنات. الإرسال يجري في مهمة يملكها الستور
/// (محصّنة ضد إلغاء الإيماءة)، وكل تبادل يُحفظ تلقائيًا بالباك-إند. المرحلة (أ):
/// محادثات متعددة + حفظ + سجل + بحث نصي؛ المرحلة (ب) تضيف التلخيص والاسترجاع.
@MainActor
final class ChatStore: ObservableObject {
    @Published var messages: [ChatMessage] = []
    @Published var sending = false
    /// From send until the reply is complete (`sending` ends at the first word): the stop button.
    @Published private(set) var replying = false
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
    @Published private(set) var currentID: String?
    /// The field holds the last line, being edited; sending replaces it and its reply. It is
    /// this conversation's: another one opened, or a new one, ends it (it used to go along and
    /// drop the other conversation's last line, or the message itself in an empty one).
    @Published var editingLast = false

    private var sendTask: Task<String?, Never>?
    /// Bumped per send. A superseded send's cleanup must not clear `sending`
    /// for the send that replaced it.
    private var sendGeneration = 0

    /// Bumped when a conversation is opened or begun, or a line sent: one still loading then is
    /// no longer wanted (it took the place of what he had begun to write).
    private var opening = 0

    /// Which account this store is showing. `UserDefaults` is one store for the
    /// whole device, so a bare `"sandy_current_conv"` is the *previous*
    /// account's conversation id sitting there when the next one signs in. It
    /// never leaked a message — the server scopes conversations and would
    /// refuse the read — but it did decide whether the new account's latest
    /// conversation opened on its own, from an id that was not theirs.
    private var userScope = ""
    private var currentKey: String { "sandy_current_conv." + userScope }

    /// Called at the top of `bootstrap`. When the account has changed, nothing
    /// on screen or in this store belongs to the one now signed in.
    private func adoptScope(_ api: APIClient) {
        let uid = api.currentUserId ?? ""
        guard uid != userScope else { return }
        userScope = uid
        sendTask?.cancel()
        sendGeneration += 1
        opening += 1
        messages = []
        conversations = []
        currentID = nil
        editingLast = false
        errorMessage = ""
        sending = false
        replying = false
    }

    /// عند فتح التبويب: يحمّل السجل، ويستكمل آخر محادثة من اليوم أو يبدأ نظيفة.
    func bootstrap(api: APIClient) async {
        // Before the early return below, not after: a different account signing
        // in on this phone is exactly the case where there *is* a conversation
        // on screen and it must not be kept.
        adoptScope(api)
        // لو في محادثة معروضة أصلًا (رجعنا للتبويب) لا نعيد شيئًا — ولا حتى
        // القائمة: ورقة السجل بتحمّلها بنفسها لما تنفتح.
        if currentID != nil || !messages.isEmpty { return }
        await loadList(api: api)
        let savedID = UserDefaults.standard.string(forKey: currentKey)
        // A conversation asked for by name (a result on Today) wins over today's latest.
        if requested != nil || currentID != nil { return }
        if let latest = conversations.first, isToday(latest.updatedAt),
           savedID == nil || savedID == latest.id {
            await open(api: api, id: latest.id)
        }
    }

    /// A conversation asked for from elsewhere while the chat was still opening.
    private var requested: String?

    /// Opens `id` (a result on Today came from it), even while the chat is still starting.
    func openRequested(api: APIClient, id: String) async {
        requested = id
        defer { requested = nil }
        adoptScope(api)
        await open(api: api, id: id)
    }

    func loadList(api: APIClient) async {
        if conversations.isEmpty,
           let cached = DiskCache.load([ConversationMeta].self, key: "chat.list", userId: api.currentUserId) {
            conversations = cached
        }
        if let list = try? await api.listConversations() {
            conversations = list
            DiskCache.save(list, key: "chat.list", userId: api.currentUserId)
        }
    }

    private var loadingOlder = false
    /// The server's rows at a time: a shorter list has nothing before it.
    static let listPage = 200

    /// The history's last row is on screen: the ones before it, once.
    func loadOlder(api: APIClient, after id: String) async {
        guard !loadingOlder, conversations.count >= Self.listPage,
              let last = conversations.last, last.id == id else { return }
        loadingOlder = true
        defer { loadingOlder = false }
        guard let older = try? await api.listConversations(before: last.updatedAt) else { return }
        let shown = Set(conversations.map(\.id))
        conversations += older.filter { !shown.contains($0.id) }
    }

    /// One saved line of a conversation, for opening it offline.
    private struct Line: Codable {
        let role: String
        let text: String
        var attachments: [ChatAttachment]?
        var liveJob: String?
        var boards: [ChatBoardLink]?
        var parts: [ChatPart]?
        var clientMsgId: String?
    }

    private func saveLines(_ api: APIClient, id: String) {
        DiskCache.save(messages.map { Line(role: $0.role, text: $0.text, attachments: $0.attachments,
                                           liveJob: $0.liveJob, boards: $0.boards,
                                           parts: $0.parts.filter { !$0.isAction },
                                           clientMsgId: $0.clientMsgId) },
                       key: "chat." + id, userId: api.currentUserId)
    }

    func open(api: APIClient, id: String) async {
        // The conversation on screen, its reply still coming: it stays as it is.
        if id == currentID && replying { return }
        leave(api)
        opening += 1
        let mine = opening
        let loaded = try? await api.getConversation(id: id)
        guard mine == opening else { return }
        if let r = loaded {
            messages = r.messages
            saveLines(api, id: id)
        } else if let lines = DiskCache.load([Line].self, key: "chat." + id, userId: api.currentUserId) {
            messages = lines.map { ChatMessage(role: $0.role, text: $0.text, attachments: $0.attachments ?? [],
                                               clientMsgId: $0.clientMsgId, liveJob: $0.liveJob,
                                               boards: $0.boards ?? [], parts: $0.parts ?? []) }
        } else {
            return
        }
        errorMessage = ""
        if id != currentID { editingLast = false }
        currentID = id
        UserDefaults.standard.set(id, forKey: currentKey)
    }

    /// A fill asked from this conversation was open at the last look: the chat looks again every
    /// few seconds while it is, and once it closes what it said last is fetched once more.
    @Published private(set) var followingFill = false

    /// While a fill asked from the conversation on screen is open, what Sandy writes there on her
    /// own (where it is, its question, how it ended) shows without opening it again; once more
    /// as it closes. On 12 Nov her question came while the chat was open and never showed.
    /// A conversation where no fill was ever started asks nothing: on 8 Dec the app asked for
    /// his fills every five seconds with none open.
    func followFills(api: APIClient) async {
        guard let id = currentID, followingFill || messages.contains(where: { $0.liveJob != nil }) else {
            followingFill = false
            closingLook = false
            return
        }
        // Not reached this time: it looks again at the next tick.
        guard let open = try? await api.browserJobs() else { return }
        let here = open.contains { $0.thread == id }
        var changed = false
        if here || followingFill { changed = await refresh(api: api) }
        // Its end is written just after it closes: a look between the two saw it closed with
        // nothing new, and the chat stopped looking (16 Dec, a search's hotels never showed).
        if !here, followingFill, !changed, !closingLook {
            closingLook = true
            return
        }
        closingLook = false
        followingFill = here
    }

    /// The one more look a fill that just closed is given (`followFills`).
    private var closingLook = false

    /// Whether the server has a line the screen does not show, by who said what: one more, or one
    /// rewritten in place. A background search's end takes its progress line's place, so the
    /// count stays the same (16 Dec: its hotels showed only once he left the app and came back).
    /// With fewer lines than are shown, a line of ours is still being saved: nothing is new.
    static func hasNew(_ server: [ChatMessage], shown: [ChatMessage]) -> Bool {
        guard server.count >= shown.count else { return false }
        var unseen = shown.map { [$0.role, $0.text] }
        for line in server {
            guard let at = unseen.firstIndex(of: [line.role, line.text]) else { return true }
            unseen.remove(at: at)
        }
        return false
    }

    /// The conversation on screen as the server has it, when it has a line not shown (`hasNew`)
    /// and no reply of ours is coming (a line still being saved is never dropped); true when it
    /// changed. `endedJob`: background
    /// work that just ended; the first new line of hers (what she wrote with its result) is put
    /// right under the reply that started it, where its card is.
    @discardableResult
    func refresh(api: APIClient, endedJob: String? = nil) async -> Bool {
        guard let id = currentID, !replying, !sending,
              let r = try? await api.getConversation(id: id),
              id == currentID, !replying, Self.hasNew(r.messages, shown: messages) else { return false }
        // The rows already shown keep their ids: under new ones every row was taken out and put
        // back, and a pull to refresh jittered (11 Dec).
        var fresh = r.messages
        // Matched by who said what, not by place: a result put under its job's card (below) is
        // not where the server keeps it.
        var used = Set<Int>()
        for i in fresh.indices {
            guard let j = messages.indices.first(where: {
                !used.contains($0) && messages[$0].role == fresh[i].role && messages[$0].text == fresh[i].text
            }) else { continue }
            used.insert(j)
            fresh[i].id = messages[j].id
            // Its buttons too: the history keeps none, and an unused «yes» stays usable.
            if !messages[j].parts.isEmpty { fresh[i].parts = messages[j].parts }
            // And the job it started: the history does not keep it, and its card would go.
            fresh[i].job = messages[j].job
        }
        let known = Set(messages.map(\.id))
        if let endedJob, let from = fresh.firstIndex(where: { $0.job == endedJob }),
           let told = fresh.indices.first(where: { !known.contains(fresh[$0].id) && fresh[$0].role == "sandy" }),
           told > from + 1 {
            fresh.insert(fresh.remove(at: told), at: from + 1)
        }
        messages = fresh
        saveLines(api, id: id)
        return true
    }

    /// A reply still coming belongs to the conversation being left: it stops there and what
    /// arrived is kept in it, as with «stop». Cancelled bare, nothing of it was saved and the
    /// question was left with no answer.
    private func leave(_ api: APIClient) {
        if replying { stop(api: api) } else { sendTask?.cancel() }
    }

    /// محادثة جديدة فورية (كسولة): يصفّي العرض، والإنشاء الفعلي عند أول رسالة.
    func startNew(api: APIClient) {
        leave(api)
        opening += 1
        messages = []
        editingLast = false
        errorMessage = ""
        currentID = nil
        UserDefaults.standard.removeObject(forKey: currentKey)
    }

    /// Off the history now, deleted on the server when the «تراجع» offer ends.
    func delete(api: APIClient, id: String) async {
        guard let idx = conversations.firstIndex(where: { $0.id == id }) else { return }
        let removed = conversations.remove(at: idx)
        if id == currentID { startNew(api: api) }
        UndoCenter.shared.offer(
            String(format: LanguageManager.shared.s("chat.deletedToast"), removed.title),
            icon: "trash",
            undo: { [weak self] in
                guard let self, !self.conversations.contains(where: { $0.id == id }) else { return }
                self.conversations.insert(removed, at: min(idx, self.conversations.count))
            },
            commit: { [weak self] in
                do {
                    try await api.deleteConversation(id: id)
                } catch where (error as? APIError)?.status != 404 {
                    self?.notChanged(error)
                    if let self, !self.conversations.contains(where: { $0.id == id }) {
                        self.conversations.insert(removed, at: min(idx, self.conversations.count))
                    }
                } catch {}   // gone already
                await self?.loadList(api: api)
            })
    }

    /// إعادة تسمية محادثة (تحديث متفائل للعنوان) ثم مصالحة مع السيرفر.
    func rename(api: APIClient, id: String, title: String) async {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let was = conversations.first { $0.id == id }?.title
        func show(_ title: String) {
            if let i = conversations.firstIndex(where: { $0.id == id }) { conversations[i].title = title }
        }
        show(trimmed)
        do {
            try await api.renameConversation(id: id, title: trimmed)
        } catch {
            if let was { show(was) }
            notChanged(error)
        }
        await loadList(api: api)
    }

    private func notChanged(_ error: Error) {
        guard !error.isCancellation else { return }
        NoticeCenter.shared.post((error as? APIError)?.message ?? LanguageManager.shared.s("blocks.errorSave"))
    }

    /// What the error line calls the user (their preferred name), set by the chat screen.
    var userName = ""
    private var lastErrorVariant = -1
    /// The reply streaming now, so «إيقاف» can keep what already arrived.
    private var streamingID: UUID?
    private var streamingCid: String?
    private var streamingCmid: String?

    /// يرسل، يخزّن السؤال والرد، ويرجّع رد ساندي (ليقرأه الـView بالصوت).
    /// `appendUser: false` answers the line already last (regenerate); with `resendID` that
    /// line is sent again as the message it was («أعد المحاولة»).
    func send(api: APIClient, text: String, attachments: [ChatAttachment] = [],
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
                                        clientMsgId: clientMsgID))
        }
        let userLine = messages.last { $0.role == "user" }
        let userLineID = userLine?.id
        // A regenerate answers the line with the attachments it had.
        let attachments = appendUser ? attachments : (userLine?.attachments ?? [])
        sending = true
        replying = true
        errorMessage = ""
        Haptics.play(.send)
        // محادثة جديدة: المعرّف منّا (uuid) والخادم بينشئها مع أول رسالة — بلا
        // رحلة POST قبل أول حرف من الرد.
        let cid: String
        if let id = currentID {
            cid = id
        } else {
            cid = ClientID.make()
            currentID = cid
            UserDefaults.standard.set(cid, forKey: currentKey)
        }
        // No bubble of this reply yet: one kept from the reply before would be what «stop» saves.
        streamingID = nil
        streamingCid = cid
        streamingCmid = clientMsgID
        let t = Task { @MainActor () -> String? in
            defer {
                if generation == sendGeneration {
                    sending = false
                    replying = false
                    pacer.stop()
                    activity = ""
                    streamingID = nil
                }
            }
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
                if let id = sandyID, let idx = self.messages.firstIndex(where: { $0.id == id }) {
                    self.messages[idx].text = partial
                } else if sandyID == nil {
                    self.sending = false
                    let bubble = ChatMessage(role: "sandy", text: partial)
                    sandyID = bubble.id
                    self.streamingID = bubble.id
                    self.streamingCid = cid
                    self.messages.append(bubble)
                }
            }
            defer { chunks.stop() }
            do {
                let reply: String
                var drawn: [ChatAttachment] = []
                var liveJob: String?
                var boards: [ChatBoardLink] = []
                var job: String?
                var parts: [ChatPart] = []
                var robotVoice: RobotVoiceHeard?
                do {
                    let result = try await Self.withConnectionRetry(onRetry: {
                        // المحاولة الجديدة بتبدأ الرد من أوله: نشيل الفقاعة
                        // الجزئية ونرجّع مؤشّر الكتابة، فما يتكرّر النص.
                        chunks.stop()
                        if let id = sandyID { self.messages.removeAll { $0.id == id } }
                        sandyID = nil
                        if generation == self.sendGeneration { self.sending = true }
                    }, {
                        // نمرّر سيشن المحادثة فتتذكّرها ساندي مستقلة عن باقي محادثاتك.
                        // أول قطعة توصل تستبدل مؤشّر الكتابة بفقاعة نصّية تكبر تدريجياً —
                        // ردود الأدوات (زي "أضف مهمة") ما فيها قطع، بترجع دفعة وحدة بالنهاية.
                        try await api.sendMessageStreaming(text, conversationId: cid,
                                                           clientMsgId: clientMsgID,
                                                           attachments: attachments,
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
                            if partial.count > bestPartial.count { bestPartial = partial }
                            chunks.take(partial)
                        })
                    })
                    chunks.stop()
                    reply = result.reply
                    drawn = result.made
                    liveJob = result.liveJob
                    boards = result.boards
                    job = result.job
                    parts = result.parts
                    robotVoice = result.robotVoice
                    RobotVoice.shared.heard(result.robotVoice)
                    if let made = result.undoForBar { ChatStep.offerUndo(made, api: api) }
                    if let radio = result.radio { RadioPlayer.shared.apply(radio) } else { RadioPlayer.shared.heard() }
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
                if let id = sandyID, let idx = messages.firstIndex(where: { $0.id == id }) {
                    messages[idx].text = reply
                    messages[idx].attachments = drawn
                    messages[idx].liveJob = liveJob
                    messages[idx].boards = boards
                    messages[idx].job = job
                    messages[idx].parts = parts
                    messages[idx].robotVoice = robotVoice
                } else if sandyID == nil {
                    messages.append(ChatMessage(role: "sandy", text: reply, attachments: drawn, liveJob: liveJob,
                                                boards: boards, job: job, parts: parts, robotVoice: robotVoice))
                }
                // A fill began with this reply: the chat follows it until it closes.
                if liveJob != nil { followingFill = true }
                saveLines(api, id: cid)
                // حفظ الرد وتحديث القائمة بالخلفية — الرد ظاهر، وصوت ساندي ما
                // بيستنّاهم. بالترتيب: رسالة المستخدم قبل الرد (منها العنوان).
                Task {
                    _ = await saveUser.value
                    try? await api.appendMessage(cid: cid, role: "sandy", text: reply, attachments: drawn,
                                                 clientMsgId: clientMsgID, liveJob: liveJob,
                                                 boards: boards, parts: parts)
                    await self.loadList(api: api)
                }
                Announce.say(String(format: LanguageManager.shared.s("a11y.replyArrived"), reply))
                // A reply may have added or changed things the other tabs show.
                NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
                ReviewPrompter.shared.noteReply()
                return reply
            } catch {
                if !error.isCancellation {
                    // The line itself is marked, with «أعد المحاولة» on it.
                    if let id = userLineID, let idx = messages.firstIndex(where: { $0.id == id }) {
                        messages[idx].failed = true
                        messages[idx].failedSend = clientMsgID
                    }
                    errorMessage = errorLine(error)
                    ReviewPrompter.shared.noteError()
                    Announce.say(errorMessage)
                    Haptics.play(.failure)
                }
                return nil
            }
        }
        sendTask = t
        return await t.value
    }

    /// What the server said when it refused (a limit, a turn still going), or that the reply was
    /// cut; when it could not be reached, or said nothing, one of her own lines.
    private func errorLine(_ error: Error) -> String {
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
    func stop(api: APIClient) {
        sendTask?.cancel()
        sendGeneration += 1
        sending = false
        replying = false
        pacer.stop()
        activity = ""
        guard let cid = streamingCid, let cmid = streamingCmid else { return }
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

    /// A failed line, sent again as the same message: last, so the reply follows it, and under
    /// its own id, so a turn the server already ran is answered from its ledger, not run again.
    func retry(api: APIClient, _ message: ChatMessage) async -> String? {
        // A reply coming now would be stopped with nothing said (the button is off meanwhile).
        guard !replying, !stopping, let idx = messages.firstIndex(where: { $0.id == message.id }) else { return nil }
        var line = messages.remove(at: idx)
        // What arrived of its reply: the whole one takes its place.
        if messages.indices.contains(idx), messages[idx].cut { messages.remove(at: idx) }
        let failedSend = line.failedSend ?? line.clientMsgId
        line.failed = false
        line.failedSend = nil
        messages.append(line)
        errorMessage = ""
        return await send(api: api, text: line.text, appendUser: false,
                          resendID: failedSend ?? ClientID.make())
    }

    /// A button under a reply. «تراجع» takes back what the reply did; a send button says its
    /// words as his next message. The button goes once pressed, so a «yes» is never sent twice
    /// and an undo never runs twice; an undo that failed puts its button back.
    func act(api: APIClient, _ part: ChatPart, on id: UUID) async -> String? {
        guard !replying, !stopping, let idx = messages.firstIndex(where: { $0.id == id }),
              let at = messages[idx].parts.firstIndex(of: part) else { return nil }
        switch part {
        case .undo(_, let turn):
            messages[idx].parts.remove(at: at)
            let back = await ChatStep.takeBack(turn: turn, api: api)
            guard let i = messages.firstIndex(where: { $0.id == id }) else { return nil }
            if back.done {
                // The server's words when it sends them, else the app's own.
                messages[i].undoneLine = back.said ?? LanguageManager.shared.s("chat.undo.line")
            } else {
                messages[i].parts.insert(part, at: min(at, messages[i].parts.count))
            }
            return nil
        case .send(_, let text):
            // The question is answered: its other answers go with it.
            messages[idx].parts.removeAll { if case .send = $0 { return true } else { return false } }
            return await send(api: api, text: text)
        case .callout, .chart, .link, .compare:
            return nil
        }
    }

    /// Sandy's last reply, written again: dropped here and on the server, the same line re-answered.
    func regenerate(api: APIClient) async -> String? {
        guard !sending, !stopping, messages.last?.role == "sandy", let cid = currentID,
              let at = messages.lastIndex(where: { $0.role == "user" }) else { return nil }
        let line = messages[at]
        // Her reply, and what background work wrote after it: all of it follows the line.
        let dropped = Array(messages[(at + 1)...])
        messages.removeSubrange((at + 1)...)
        errorMessage = ""
        // The old reply's changes (a task it added, a reminder it moved) are taken back.
        guard await rewound(api, cid: cid, keepUser: true, line: line.clientMsgId) else {
            messages.append(contentsOf: dropped)
            return nil
        }
        NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
        let reply = await send(api: api, text: line.text, appendUser: false)
        showRewindKept()
        return reply
    }

    /// The user's last line, edited: it and its reply go, the new line is sent in their place.
    func editLast(api: APIClient, to text: String) async -> String? {
        guard !sending, !stopping, let idx = messages.lastIndex(where: { $0.role == "user" }) else { return nil }
        let kept = messages[idx].attachments   // the edit changes the words, not what came with them
        let dropped = Array(messages[idx...])
        messages.removeSubrange(idx...)
        errorMessage = ""
        if let cid = currentID {
            guard await rewound(api, cid: cid, keepUser: false, line: dropped.first?.clientMsgId) else {
                messages.append(contentsOf: dropped)
                return nil
            }
            NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
        }
        let reply = await send(api: api, text: text, attachments: kept)
        showRewindKept()
        return reply
    }

    /// The server's word that the old reply's writes stayed (taking them back would pass his
    /// tables' limits): shown once the new reply is in, never dropped in silence.
    private var rewindKept = ""

    private func showRewindKept() {
        guard !rewindKept.isEmpty else { return }
        errorMessage = errorMessage.isEmpty ? rewindKept : rewindKept + "\n" + errorMessage
        Announce.say(rewindKept)
        rewindKept = ""
    }

    /// The last reply dropped on the server; false (with the reason shown) when it was not,
    /// so nothing is answered twice. A stopped turn still running holds it back a moment.
    private func rewound(_ api: APIClient, cid: String, keepUser: Bool, line: String?) async -> Bool {
        do {
            rewindKept = try await api.rewindConversation(id: cid, keepUser: keepUser, line: line) ?? ""
            return true
        } catch {
            if !error.isCancellation {
                errorMessage = (error as? APIError)?.code == "turn_running"
                    ? LanguageManager.shared.s("chat.stillStopping") : errorLine(error)
                Announce.say(errorMessage)
            }
            return false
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

    private func isToday(_ iso: String) -> Bool {
        let today = Self.iso.string(from: Date()).prefix(10)
        return iso.prefix(10) == today
    }
}

/// What a tool's name means on screen while it runs.
@MainActor
enum ChatStep {
    /// Her live line when the server sent one, else what the tool's name means.
    static func text(_ tool: String, line: String?) -> String {
        if let line, !line.trimmingCharacters(in: .whitespaces).isEmpty { return line }
        return label(tool)
    }

    static func label(_ tool: String) -> String {
        let lang = LanguageManager.shared
        let key = "chat.step." + tool
        let text = lang.s(key)
        return text == key ? lang.s("chat.step.other") : text
    }

    /// A reply deleted or changed something: the «… · تراجع» bar for a few seconds, which
    /// puts it back on the server; the tabs reload either way it ends.
    @MainActor
    static func offerUndo(_ made: ChatUndo, api: APIClient) {
        let lang = LanguageManager.shared
        UndoCenter.shared.offer(String(format: lang.s("chat.undo.offer"), made.label),
                                icon: "arrow.uturn.backward") {
            Task { @MainActor in await takeBack(turn: made.turn, api: api) }
        }
    }

    /// Takes back what a reply did (`POST /api/undo`), says how it went, and the tabs reload
    /// either way. `done` when it was taken back, with the server's `said` when it sent one.
    @MainActor @discardableResult
    static func takeBack(turn: String, api: APIClient) async -> (done: Bool, said: String?) {
        let lang = LanguageManager.shared
        defer { NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil) }
        do {
            let said = try await api.undoReply(turn: turn)
            NoticeCenter.shared.post(said ?? lang.s("chat.undo.done"))
            return (true, said)
        } catch {
            NoticeCenter.shared.post(lang.s("chat.undo.failed"))
            return (false, nil)
        }
    }
}

extension Notification.Name {
    /// Sandy changed the blocks from chat (a reply, or a reply taken back): the tabs reload.
    static let sandyBlocksChanged = Notification.Name("sandyBlocksChanged")
    /// A task changed away from the Tasks screen (the server's `{"sync": "tasks"}`).
    static let sandyTasksChanged = Notification.Name("sandyTasksChanged")
    /// A skill changed away from the Skills screen (the server's `{"sync": "skills"}`).
    static let sandySkillsChanged = Notification.Name("sandySkillsChanged")
    /// One of his tables changed away from this phone (the server's `{"sync": "tables"}`).
    static let sandyTablesChanged = Notification.Name("sandyTablesChanged")
    /// One of his pages changed away from its screen (a press, or the server's `{"sync": "boards"}`).
    static let sandyBoardsChanged = Notification.Name("sandyBoardsChanged")
}

/// Hands on the newest of many quick steps, the first at once and then one every `gap`.
@MainActor
final class ChunkPacer {
    static let gap: Duration = .milliseconds(66)
    private let show: (String) -> Void
    private var waiting: String?
    private var timer: Task<Void, Never>?

    init(show: @escaping (String) -> Void) { self.show = show }

    func take(_ partial: String) {
        waiting = partial
        guard timer == nil else { return }
        flush()
        timer = Task { [weak self] in
            while true {
                try? await Task.sleep(for: Self.gap)
                guard !Task.isCancelled, let self else { return }
                guard self.waiting != nil else { self.timer = nil; return }
                self.flush()
            }
        }
    }

    /// Nothing more is shown: the whole reply is here, or it was stopped.
    func stop() {
        timer?.cancel()
        timer = nil
        waiting = nil
    }

    private func flush() {
        guard let next = waiting else { return }
        waiting = nil
        show(next)
    }
}
