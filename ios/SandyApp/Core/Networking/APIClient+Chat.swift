import Foundation

private struct ConversationListResponse: Decodable {
    let items: [Row]?

    struct Row: Decodable {
        let id: String?
        let title: String?
        let updatedAt: String?

        enum CodingKeys: String, CodingKey {
            case id, title
            case updatedAt = "updated_at"
        }
    }
}

struct ConversationPage {
    let messages: [ChatMessage]
    /// What to pass as `before` for the page older than this one; nil at the thread's start.
    let next: Int?
}

private struct ConversationDetailResponse: Decodable {
    let messages: [Row]?
    let next: Int?

    struct Row: Decodable {
        let seq: Int?
        let role: String?
        let text: String?
        let attachments: [ChatAttachment]?
        let live: ChatLive?
        let boards: [ChatBoardLink]?
        let parts: KeptParts?
        let client_msg_id: String?
        let reply_to: String?
    }
}

/// What a streamed reply came to: its words, what Sandy made (a picture she drew, a file such as
/// a table's CSV), what «تراجع» takes back, the fill it named, and the pages she made or changed.
struct ChatReply {
    let reply: String
    let made: [ChatAttachment]
    let undo: ChatUndo?
    let liveJob: String?
    var boards: [ChatBoardLink] = []
    /// Background work the reply started (`work_later`).
    var jobs: [String] = []
    /// The radio's change (`radio_play`, `radio_control`): the phone's player does it.
    var radio: RadioCommand?
    /// What shows under the words: notes, charts, links and buttons (`parts`).
    var parts: [ChatPart] = []
    /// With his «reply on the robot» switch on: said by the robot, or why not (`robot_voice`).
    var robotVoice: RobotVoiceHeard?
    /// His month's allowance is near its end, or used (`allowance`): said under the reply.
    var allowanceLine: String?

    /// The «تراجع» bar for what the reply did, unless a button under it already offers that:
    /// never two undo buttons for one reply.
    var undoForBar: ChatUndo? { parts.contains(where: \.isUndo) ? nil : undo }
}

/// A page a reply made or changed: «open the page» under it.
struct ChatBoardLink: Codable, Hashable {
    let id: String
    let title: String
}

/// The fill a reply names (`{job}`), as the server sends and keeps it.
struct ChatLive: Codable, Hashable {
    let job: String
}

private struct AttachmentSaved: Decodable { let item: ChatAttachment? }

/// A message as the history keeps it.
private struct MessageAppend: Encodable {
    let role: String
    let text: String
    let attachments: [ChatAttachment]?
    /// The send's id, on its user line and on the reply: the server keeps each once (it writes
    /// both itself too), and a rewind takes back that line's turn and no other.
    let clientMsgId: String?
    /// The fill a reply of Sandy's named, kept for its «خليني أشوف».
    let live: ChatLive?
    /// The pages a reply of Sandy's made or changed, kept for its «افتح الصفحة».
    let boards: [ChatBoardLink]?
    /// Its notes, charts and links, kept so they are there again when the chat is opened (its
    /// buttons are not: an old «yes» or undo must not come back).
    let parts: [ChatPart]?

    enum CodingKeys: String, CodingKey {
        case role, text, attachments, live, boards, parts
        case clientMsgId = "client_msg_id"
    }
}

/// Reports how much of an upload has gone out (0…1).
private final class UploadProgress: NSObject, URLSessionTaskDelegate {
    let report: @Sendable (Double) -> Void
    init(_ report: @escaping @Sendable (Double) -> Void) { self.report = report }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64,
                    totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        guard totalBytesExpectedToSend > 0 else { return }
        report(Double(totalBytesSent) / Double(totalBytesExpectedToSend))
    }
}

private struct ConversationSearchResponse: Decodable {
    let items: [Row]?

    struct Row: Decodable {
        let id: String?
        let title: String?
        let snippet: String?
        let updatedAt: String?

        enum CodingKeys: String, CodingKey {
            case id, title, snippet
            case updatedAt = "updated_at"
        }
    }
}

extension APIClient {
    /// نفس /api/agent بس SSE: `onChunk` بياخد النص التراكمي (ردود الأدوات بتيجي دفعة وحدة).
    /// `onStep` gets a tool about to run and, with the live lines on, what she does in his words
    /// (`step_lines`); without one the screen names the tool itself (`ChatStep.label`).
    /// `clientMsgId` is the idempotency key; only `.connection` errors are retryable.
    func sendMessageStreaming(
        _ text: String,
        conversationId: String? = nil,
        clientMsgId: String? = nil,
        attachments: [ChatAttachment] = [],
        onStep: (@MainActor (String, String?) -> Void)? = nil,
        onChunk: @MainActor @escaping (String) -> Void
    ) async throws -> ChatReply {
        let lang = await LanguageManager.shared.lang.rawValue
        let body = Self.agentBody(text, lang: lang, conversationId: conversationId, clientMsgId: clientMsgId,
                                  attachments: attachments)
        let sentToken = token
        var req = try prepared("/api/agent/stream", method: "POST", timeout: 60, token: sentToken)
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        let bytes: URLSession.AsyncBytes
        let resp: URLResponse
        do {
            // No transport retry mid-stream; the caller resends with the same `clientMsgId`.
            // `req.timeoutInterval` is the idle bound here.
            (bytes, resp) = try await APIClient.session.bytes(for: req)
        } catch let urlError as URLError {
            throw Self.notReached(urlError)
        }
        var refusal = Data()
        if ((resp as? HTTPURLResponse)?.statusCode ?? 0) >= 400 {
            // ردود الخطأ ما بتنستريم — نقرأ الجسم الصغير عادي.
            for try await byte in bytes { refusal.append(byte) }
        }
        try accepted(resp, body: refusal, sent: sentToken)

        var done: ChatReply?
        do {
            for try await line in bytes.lines {
                guard line.hasPrefix("data: "),
                      let data = line.dropFirst("data: ".count).data(using: .utf8),
                      let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
                else { continue }
                if let err = obj["error"] as? String {
                    throw APIError(message: obj["message"] as? String ?? L10nErrors.s("failed"),
                                   code: err, kind: .server)
                }
                if obj["done"] as? Bool == true {
                    done = Self.doneReply(obj)
                    break
                }
                // A tool about to run, so the screen can say what Sandy is doing.
                if let step = obj["step"] as? String {
                    await onStep?(step, obj["line"] as? String)
                } else if let partial = obj["text"] as? String {
                    await onChunk(partial)
                }
            }
        } catch let urlError as URLError {
            throw Self.notReached(urlError, line: "replyCut")
        }
        // A stream cut before `done` is a connection failure: the caller retries with the same key.
        guard let done else {
            throw APIError(message: L10nErrors.s("replyCut"), kind: .connection)
        }
        return done
    }

    /// What a chat turn sends: the line, its language, and the conversation, key and
    /// attachments when there are any.
    static func agentBody(_ text: String, lang: String, conversationId: String?, clientMsgId: String?,
                          attachments: [ChatAttachment]) -> [String: Any] {
        var body: [String: Any] = ["message": text, "lang": lang]
        if let cid = conversationId, !cid.isEmpty { body["conversation_id"] = cid }
        if let key = clientMsgId, !key.isEmpty { body["client_msg_id"] = key }
        if !attachments.isEmpty { body["attachments"] = attachments.map(\.id) }
        return body
    }

    /// The stream's `done` event as the reply: its text and what it made, can undo, fills or pages.
    static func doneReply(_ obj: [String: Any]) -> ChatReply {
        var made: [ChatAttachment] = []
        var undo: ChatUndo?
        var liveJob: String?
        var boards: [ChatBoardLink] = []
        let finalReply = obj["reply"] as? String ?? ""
        // A picture Sandy drew, kept on the server as an attachment.
        if let drawn = obj["image"] as? [String: Any], let id = drawn["id"] as? String {
            made.append(ChatAttachment(id: id, kind: "image", name: drawn["name"] as? String ?? ""))
        }
        // A file she made (a table's CSV), kept the same way: a chip that shares it.
        for file in obj["files"] as? [[String: Any]] ?? [] {
            if let id = file["id"] as? String {
                made.append(ChatAttachment(id: id, kind: "file", name: file["name"] as? String ?? ""))
            }
        }
        // The reply deleted or changed something: «تراجع» can take it back.
        if let made = obj["undo"] as? [String: Any], let turn = made["turn"] as? String {
            undo = ChatUndo(turn: turn, label: made["label"] as? String ?? "")
        }
        // A fill it named: «خليني أشوف» under the reply.
        if let live = obj["live"] as? [String: Any], let job = live["job"] as? String, !job.isEmpty {
            liveJob = job
        }
        // A page she made or changed: «open the page» under the reply.
        for page in obj["boards"] as? [[String: Any]] ?? [] {
            if let id = page["id"] as? String, !id.isEmpty {
                boards.append(ChatBoardLink(id: id, title: page["title"] as? String ?? ""))
            }
        }
        // Background work it started: a card for each under the reply (`JobCard`).
        let jobs = (obj["jobs"] as? [String] ?? []).filter { !$0.isEmpty }
        return ChatReply(reply: finalReply, made: made, undo: undo, liveJob: liveJob, boards: boards, jobs: jobs,
                         radio: RadioCommand.from(obj["radio"]), parts: ChatPart.list(obj["parts"]),
                         robotVoice: RobotVoiceHeard.from(obj["robot_voice"]),
                         allowanceLine: AllowanceNotice.line(obj["allowance"]))
    }

    // MARK: - المرفقات

    /// Uploads a photo or a document for the chat; `progress` gets 0…1 as it goes out.
    /// A refusal (too big, a type Sandy cannot read) comes back with the line to show.
    /// Sent again under its `id` (the pick, not the picture) it is kept once.
    func uploadAttachment(_ data: Data, id: String, name: String, mime: String,
                          progress: @escaping @Sendable (Double) -> Void) async throws -> ChatAttachment {
        let sentToken = token
        let req = try prepared("/api/attachments", method: "POST", timeout: 120, token: sentToken)
        let body = try JSONSerialization.data(withJSONObject: [
            "id": id, "data": data.base64EncodedString(), "name": name, "mime": mime])
        let (out, resp): (Data, URLResponse)
        do {
            (out, resp) = try await APIClient.session.upload(for: req, from: body,
                                                             delegate: UploadProgress(progress))
        } catch let urlError as URLError {
            throw Self.notReached(urlError)
        }
        try accepted(resp, body: out, sent: sentToken)
        guard let item = (try? JSONDecoder().decode(AttachmentSaved.self, from: out))?.item else {
            throw APIError(message: L10nErrors.s("unreadable"), kind: .server)
        }
        return item
    }

    /// An attachment's bytes (a photo to show, a drawn image to save).
    func attachmentData(id: String) async throws -> Data {
        try await rawGet("/api/attachments/\(id)/file", timeout: 60)
    }

    // MARK: - سجل المحادثات

    /// The newest first; `before` (a row's `updatedAt`) asks for the ones from there back.
    func listConversations(before: String? = nil) async throws -> [ConversationMeta] {
        let from = before.map { "?before=\(URLEscape.query($0))" } ?? ""
        let r: ConversationListResponse = try await fetch("/api/conversations" + from)
        return (r.items ?? []).map {
            ConversationMeta(id: $0.id ?? "",
                             title: $0.title ?? "",
                             updatedAt: $0.updatedAt ?? "")
        }
    }

    /// The lines of a conversation asked for at a time.
    static let linesPage = 100

    /// A page of the conversation, oldest first: its newest lines, or those before `before`.
    func getConversation(id: String, before: Int? = nil) async throws -> ConversationPage {
        // `limit` says this app knows pages: one that asks for none is sent the whole thread.
        let older = before.map { "&before=\($0)" } ?? ""
        let r: ConversationDetailResponse = try await fetch(
            "/api/conversations/\(id)?limit=\(Self.linesPage)\(older)")
        let msgs = (r.messages ?? []).compactMap { m -> ChatMessage? in
            guard let role = m.role else { return nil }
            let files = m.attachments ?? []
            guard !(m.text ?? "").isEmpty || !files.isEmpty else { return nil }
            return ChatMessage(role: role, text: m.text ?? "", attachments: files,
                               clientMsgId: m.client_msg_id, replyTo: m.reply_to, liveJob: m.live?.job,
                               boards: m.boards ?? [], parts: m.parts?.parts ?? [], seq: m.seq)
        }
        return ConversationPage(messages: msgs, next: r.next)
    }

    func appendMessage(cid: String, role: String, text: String,
                       attachments: [ChatAttachment] = [], clientMsgId: String? = nil,
                       liveJob: String? = nil, boards: [ChatBoardLink] = [],
                       parts: [ChatPart] = []) async throws {
        let kept = parts.filter { !$0.isAction }
        try await send("/api/conversations/\(cid)/messages", method: "POST",
                       body: MessageAppend(role: role, text: text,
                                           attachments: attachments.isEmpty ? nil : attachments,
                                           clientMsgId: clientMsgId, live: liveJob.map(ChatLive.init),
                                           boards: boards.isEmpty ? nil : boards,
                                           parts: kept.isEmpty ? nil : kept))
    }

    /// Drops the last reply (and, unless `keepUser`, the line it answered) on the server and
    /// in Sandy's memory of the thread, before a regenerate or an edited resend. Returns the
    /// server's warning when the old reply's writes could not be taken back (they stay), else nil.
    /// `line` is the user's line it is about: the server drops nothing when its last is another,
    /// unless `andAfter`: an older line, which goes with all that came after it.
    func rewindConversation(id: String, keepUser: Bool, line: String?,
                            andAfter: Bool = false) async throws -> String? {
        let r: RewindResult = try await fetch("/api/conversations/\(id)/rewind", method: "POST",
                                              body: Rewind(keep_user: keepUser, client_msg_id: line,
                                                           and_after: andAfter))
        return r.kept
    }

    /// The reply was stopped after `partial`: the server stops the turn (if still running) and
    /// Sandy remembers only what was shown, marked as cut.
    func stopReply(conversationId: String, partial: String, clientMsgId: String) async throws {
        try await send("/api/conversations/\(conversationId)/stop", method: "POST",
                       body: ["partial": partial, "client_msg_id": clientMsgId])
    }

    func renameConversation(id: String, title: String) async throws {
        try await send("/api/conversations/\(id)", method: "PATCH",
                       body: ["title": title])
    }

    func deleteConversation(id: String) async throws {
        try await send("/api/conversations/\(id)", method: "DELETE")
    }

    func searchConversations(q: String) async throws -> [ConversationHit] {
        let r: ConversationSearchResponse = try await fetch("/api/conversations/search?q=\(URLEscape.query(q))")
        return (r.items ?? []).map {
            ConversationHit(id: $0.id ?? "",
                            title: $0.title ?? "",
                            snippet: $0.snippet ?? "",
                            updatedAt: $0.updatedAt ?? "")
        }
    }

    // MARK: - صوت ساندي

    /// صوت ساندي (WAV من جيميني) لنصّ معيّن؛ بايتات خام. Past the timeout the phone's own voice
    /// reads it (`SpeechManager`): her voice a minute after the reply is worse than none.
    func synthesizeVoice(text: String, mood: String = "neutral") async throws -> Data {
        try await rawPost("/api/voice/tts", body: ["text": text, "mood": mood], timeout: 20)
    }
}

private struct Rewind: Encodable {
    let keep_user: Bool
    let client_msg_id: String?
    let and_after: Bool
}
private struct RewindResult: Decodable { let kept: String? }
