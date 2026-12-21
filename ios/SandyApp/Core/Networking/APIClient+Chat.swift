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

private struct ConversationDetailResponse: Decodable {
    let title: String?
    let messages: [Row]?
    /// The `seq` to pass back as `before` for the page older than this one, while there is one.
    let next: Int?

    struct Row: Decodable {
        let seq: Int?
        let role: String?
        let text: String?
        let attachments: [ChatAttachment]?
        let live: ChatLive?
        let boards: [ChatBoardLink]?
        let parts: KeptParts?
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
    var job: String?
    /// The radio's change (`radio_play`, `radio_control`): the phone's player does it.
    var radio: RadioCommand?
    /// What shows under the words: notes, charts, links and buttons (`parts`).
    var parts: [ChatPart] = []
    /// With his «reply on the robot» switch on: said by the robot, or why not (`robot_voice`).
    var robotVoice: RobotVoiceHeard?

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
    /// The send's id on a user line: a rewind takes back that line's turn and no other.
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
        guard let url = URL(string: baseURL + "/api/agent/stream") else {
            throw APIError(message: L10nErrors.s("badAddress"))
        }
        let lang = await LanguageManager.shared.lang.rawValue
        var bodyDict: [String: Any] = ["message": text, "lang": lang]
        if let cid = conversationId, !cid.isEmpty { bodyDict["conversation_id"] = cid }
        if let key = clientMsgId, !key.isEmpty { bodyDict["client_msg_id"] = key }
        if !attachments.isEmpty { bodyDict["attachments"] = attachments.map(\.id) }

        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 60
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let sentToken = token
        if let t = sentToken { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
        req.setValue(AppLocale.lang.rawValue, forHTTPHeaderField: "X-Lang")
        req.setValue(TimeZone.current.identifier, forHTTPHeaderField: "X-Timezone")
        req.httpBody = try JSONSerialization.data(withJSONObject: bodyDict)

        let bytes: URLSession.AsyncBytes
        let resp: URLResponse
        do {
            // No transport retry mid-stream; the caller resends with the same `clientMsgId`.
            // `req.timeoutInterval` is the idle bound here.
            (bytes, resp) = try await APIClient.session.bytes(for: req)
        } catch let urlError as URLError {
            // Cancellation keeps its identity (see `perform`).
            if urlError.code == .cancelled { throw urlError }
            throw APIError(message: L10nErrors.s("connection"), kind: .connection)
        }
        keepRenewed(resp, sent: sentToken)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        if code == 401 {
            // Same rule as `perform`: only the current session dying signs out.
            if let s = sentToken, s == token { onUnauthorized?() }
            throw APIError(message: L10nErrors.s("sessionEnded"), kind: .unauthorized)
        }
        if code >= 400 {
            // ردود الخطأ ما بتنستريم — نقرأ الجسم الصغير عادي.
            var data = Data()
            for try await byte in bytes { data.append(byte) }
            let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            throw APIError(message: (json["message"] as? String) ?? (json["error"] as? String) ?? String(format: L10nErrors.s("code"), "\(code)"),
                           code: json["error"] as? String, kind: .server)
        }

        var done: ChatReply?
        do {
            for try await line in bytes.lines {
                guard line.hasPrefix("data: "),
                      let data = line.dropFirst("data: ".count).data(using: .utf8),
                      let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
                else { continue }
                if let err = obj["error"] as? String {
                    let message = (obj["message"] as? String)
                        ?? (err == "internal_error" ? L10nErrors.s("sorry") : err)
                    throw APIError(message: message, code: err, kind: .server)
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
            if urlError.code == .cancelled { throw urlError }
            throw APIError(message: L10nErrors.s("replyCut"), kind: .connection)
        }
        // A stream cut before `done` is a connection failure: the caller retries with the same key.
        guard let done else {
            throw APIError(message: L10nErrors.s("replyCut"), kind: .connection)
        }
        return done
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
        // Background work it started: the job's card under the reply (`JobCard`).
        let job = (obj["job"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return ChatReply(reply: finalReply, made: made, undo: undo, liveJob: liveJob, boards: boards, job: job,
                         radio: RadioCommand.from(obj["radio"]), parts: ChatPart.list(obj["parts"]),
                         robotVoice: RobotVoiceHeard.from(obj["robot_voice"]))
    }

    // MARK: - المرفقات

    /// Uploads a photo or a document for the chat; `progress` gets 0…1 as it goes out.
    /// A refusal (too big, a type Sandy cannot read) comes back with the line to show.
    func uploadAttachment(_ data: Data, name: String, mime: String,
                          progress: @escaping @Sendable (Double) -> Void) async throws -> ChatAttachment {
        guard let url = URL(string: baseURL + "/api/attachments") else {
            throw APIError(message: L10nErrors.s("badAddress"))
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 120
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let t = token { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
        req.setValue(AppLocale.lang.rawValue, forHTTPHeaderField: "X-Lang")
        req.setValue(TimeZone.current.identifier, forHTTPHeaderField: "X-Timezone")
        let body = try JSONSerialization.data(withJSONObject: [
            "data": data.base64EncodedString(), "name": name, "mime": mime])
        let (out, resp): (Data, URLResponse)
        do {
            (out, resp) = try await APIClient.session.upload(for: req, from: body,
                                                             delegate: UploadProgress(progress))
        } catch let urlError as URLError {
            if urlError.code == .cancelled { throw urlError }
            throw APIError(message: L10nErrors.s("connection"), kind: .connection)
        }
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = (try? JSONSerialization.jsonObject(with: out)) as? [String: Any] ?? [:]
        guard code < 400, let saved = try? JSONDecoder().decode(AttachmentSaved.self, from: out),
              let item = saved.item else {
            throw APIError(message: json["message"] as? String ?? String(format: L10nErrors.s("code"), "\(code)"),
                           code: json["error"] as? String, kind: .server)
        }
        return item
    }

    /// An attachment's bytes (a photo to show, a drawn image to save).
    func attachmentData(id: String) async throws -> Data {
        try await rawGet("/api/attachments/\(id)/file", timeout: 60)
    }

    // MARK: - سجل المحادثات

    func listConversations() async throws -> [ConversationMeta] {
        let r: ConversationListResponse = try await fetch("/api/conversations")
        return (r.items ?? []).map {
            ConversationMeta(id: $0.id ?? "",
                             title: $0.title ?? "",
                             updatedAt: $0.updatedAt ?? "")
        }
    }

    /// A page of the conversation, oldest first: its newest lines, or those before `before`.
    /// `next` is what to pass as `before` for the page older than it, nil at the thread's start.
    func getConversation(id: String, before: Int? = nil) async throws
        -> (title: String, messages: [ChatMessage], next: Int?) {
        let page = before.map { "?before=\($0)" } ?? ""
        let r: ConversationDetailResponse = try await fetch("/api/conversations/\(id)\(page)")
        let msgs = (r.messages ?? []).compactMap { m -> ChatMessage? in
            guard let role = m.role else { return nil }
            let files = m.attachments ?? []
            guard !(m.text ?? "").isEmpty || !files.isEmpty else { return nil }
            return ChatMessage(role: role, text: m.text ?? "", attachments: files, liveJob: m.live?.job,
                               boards: m.boards ?? [], parts: m.parts?.parts ?? [], seq: m.seq)
        }
        return (r.title ?? "", msgs, r.next)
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
    func rewindConversation(id: String, keepUser: Bool) async throws -> String? {
        let r: RewindResult = try await fetch("/api/conversations/\(id)/rewind", method: "POST",
                                              body: ["keep_user": keepUser])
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

    /// صوت ساندي (WAV من جيميني) لنصّ معيّن؛ بايتات خام، فبيضل على URLSession مباشرة.
    func synthesizeVoice(text: String, mood: String = "neutral") async throws -> Data {
        guard let url = URL(string: baseURL + "/api/voice/tts") else {
            throw APIError(message: L10nErrors.s("badAddress"))
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let t = token { req.setValue("Bearer \(t)", forHTTPHeaderField: "Authorization") }
        req.setValue(AppLocale.lang.rawValue, forHTTPHeaderField: "X-Lang")
        req.setValue(TimeZone.current.identifier, forHTTPHeaderField: "X-Timezone")
        req.httpBody = try JSONSerialization.data(withJSONObject: ["text": text, "mood": mood])
        let (data, resp) = try await APIClient.sendWithRetry(
            req, method: req.httpMethod ?? "GET")
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        if code >= 400 { throw APIError(message: String(format: L10nErrors.s("voiceUnavailable"), "\(code)")) }
        return data
    }
}

private struct RewindResult: Decodable { let kept: String? }
