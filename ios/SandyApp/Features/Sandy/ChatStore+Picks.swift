import Foundation

/// A photo or a file picked with no internet: not on the server yet, its bytes on the phone. It is
/// sent under the pick's own id each time, so the server keeps it once.
struct WaitingPick: Codable, Equatable {
    let id: String
    let name: String
    let mime: String
    let isImage: Bool

    /// A pick with its bytes, while it stands above the field.
    struct Bytes {
        let pick: WaitingPick
        let data: Data
    }

    /// How it shows in its line until the server names it.
    var shown: ChatAttachment { ChatAttachment(id: id, kind: isImage ? "image" : "file", name: name) }

    /// This run's copy: `DiskCache` writes in the background, and a read just after would miss it.
    @MainActor static var held: [String: Data] = [:]

    /// Named under `ChatStore.unsentKey`, so a sign-out spares it with the lines.
    @MainActor private static func key(_ id: String) -> String { ChatStore.unsentKey + "." + id }

    @MainActor func keep(_ data: Data, _ api: APIClient) {
        Self.held[id] = data
        DiskCache.save(data, key: Self.key(id), userId: api.currentUserId)
    }

    @MainActor static func bytes(_ id: String, _ api: APIClient) -> Data? {
        held[id] ?? DiskCache.load(Data.self, key: key(id), userId: api.currentUserId)
    }

    @MainActor func drop(_ api: APIClient) {
        Self.held[id] = nil
        DiskCache.remove(key: Self.key(id), userId: api.currentUserId)
    }
}

/// A line whose photos or files never went up is nowhere but on the phone, so it is kept there
/// (`ChatStore+Offline.swift`) from its first send until they are up. Then it is a line like any other.
extension ChatStore {
    /// The line's attachments with every waiting pick up; nil when one did not go (the line is
    /// marked and said, or the send was stopped).
    func takeUp(_ api: APIClient, _ line: ChatMessage?, cid: String, clientMsgID: String) async -> [ChatAttachment]? {
        guard var line, !line.picks.isEmpty else { return line?.attachments ?? [] }
        let key = line.clientMsgId ?? clientMsgID
        let waited = Self.unsent(api).contains { $0.clientMsgId == key }
        // Kept before the first and after each: closing the app or leaving meanwhile loses nothing.
        func keep() {
            Self.keepWaiting(api, cid: cid, clientMsgId: key, text: line.text,
                             attachments: line.attachments, picks: line.picks, since: now())
        }
        keep()
        do {
            for pick in line.picks {
                let saved = try await Self.goUp(pick, api)
                line.attachments = line.attachments.map { $0.id == pick.id ? saved : $0 }
                line.picks.removeAll { $0.id == pick.id }
                if let idx = messages.firstIndex(where: { $0.id == line.id }) {
                    messages[idx].attachments = line.attachments
                    messages[idx].picks = line.picks
                }
                keep()
                pick.drop(api)
            }
            if !waited { forgetUnsent(api, key) }
            return line.attachments
        } catch {
            if !error.isCancellation {
                sendFailed(error, api: api, line: line.id, cid: cid, clientMsgID: clientMsgID)
            }
            return nil
        }
    }

    /// One pick to the server, tried again on a dropped line like the words are.
    private static func goUp(_ pick: WaitingPick, _ api: APIClient) async throws -> ChatAttachment {
        guard let data = WaitingPick.bytes(pick.id, api) else {
            throw APIError(message: LanguageManager.shared.s("chat.pickLost"), code: "pick_lost",
                           kind: .server, status: 404)
        }
        let saved = try await withConnectionRetry(onRetry: {}, {
            try await api.uploadAttachment(data, id: pick.id, name: pick.name, mime: pick.mime) { _ in }
        })
        try Task.checkCancellation()
        AttachmentImages.shared.renamed(pick.id, to: saved.id)
        return saved
    }

    /// A send that failed: with no internet the line waits for it. Refused, it is no longer kept,
    /// but one that is only on the phone is given up for a refusal of the line itself alone; after
    /// anything else (a busy server, the day's limit, a session that ended) it waits for his tap.
    func keepOrForget(_ api: APIClient, _ error: Error, at idx: Int, cid: String, clientMsgID: String) {
        if LoadableStore.isConnectionError(error), messages.last?.cut != true {
            waitOffline(api, line: messages[idx].id, cid: cid, clientMsgID: clientMsgID)
            return
        }
        let refused = error as? APIError
        let forGood = refused?.kind == .server && !Outbox.isNotNow(refused?.status ?? 500)
        if messages[idx].picks.isEmpty || forGood {
            forgetUnsent(api, messages[idx].clientMsgId, clientMsgID)
            messages[idx].offlineSince = nil
        } else {
            asksBeforeItGoes(api, at: idx, cid: cid, clientMsgID: clientMsgID)
        }
    }

    /// Whether the send stopped had its picks still going up. «Stop» leaves the line waiting for his
    /// tap; `leaving` its conversation, it is kept as it was and goes when he is back in it.
    func stoppedGoingUp(_ api: APIClient, cid: String, clientMsgID: String, leaving: Bool) -> Bool {
        guard let idx = messages.lastIndex(where: { $0.role == "user" }), !messages[idx].picks.isEmpty else {
            return false
        }
        guard !leaving else { return true }
        messages[idx].failed = true
        messages[idx].failedSend = clientMsgID
        asksBeforeItGoes(api, at: idx, cid: cid, clientMsgID: clientMsgID)
        return true
    }

    /// Kept as a line already past its window (`asksFirst`).
    private func asksBeforeItGoes(_ api: APIClient, at idx: Int, cid: String, clientMsgID: String) {
        Self.forgetUnsent(api, [messages[idx].clientMsgId ?? clientMsgID], droppingPicks: false)
        messages[idx].offlineSince = .distantPast
        waitOffline(api, line: messages[idx].id, cid: cid, clientMsgID: clientMsgID)
    }

    /// What an edited line carries: what it had, then what he picked while editing (four in all, as
    /// the server keeps: the ones just picked stay), and which of them are still to go up.
    static func carried(by line: ChatMessage, adding: [ChatAttachment],
                        picks: [WaitingPick]) -> ([ChatAttachment], [WaitingPick]) {
        let room = max(0, AttachmentComposer.maxItems - adding.count)
        let files = Array(line.attachments.prefix(room)) + adding
        return (files, (line.picks + picks).filter { pick in files.contains { $0.id == pick.id } })
    }
}
