import Foundation

/// A line written with no internet. It is kept on disk under its account (`unsentKey`), with its
/// own `client_msg_id`, so closing the app loses nothing. When the connection is back within
/// `sendsItselfWithin` it is sent again by itself, as the same message («أعد المحاولة»'s own path:
/// the server answers a turn it already ran from its ledger, never runs it twice); after that
/// it waits for his tap. It is no longer kept once its reply is in, or once the server refused it.
extension ChatStore {
    /// The one window: back online within it, a line written offline sends itself.
    static let sendsItselfWithin: TimeInterval = 600
    static let unsentKey = "chat.unsent"

    struct UnsentLine: Codable, Equatable {
        let cid: String
        let clientMsgId: String
        let text: String
        let since: Date
    }

    /// This run's copy by account: `DiskCache` writes in the background, so a read just after a
    /// write would find the file before it. A new run (the app opened again) reads the file.
    static var keptUnsent: [String: [UnsentLine]] = [:]

    static func unsent(_ api: APIClient) -> [UnsentLine] {
        guard let uid = api.currentUserId else { return [] }
        if let kept = keptUnsent[uid] { return kept }
        let lines = DiskCache.load([UnsentLine].self, key: unsentKey, userId: uid) ?? []
        keptUnsent[uid] = lines
        return lines
    }

    private static func keepUnsent(_ lines: [UnsentLine], _ api: APIClient) {
        guard let uid = api.currentUserId else { return }
        keptUnsent[uid] = lines
        DiskCache.save(lines, key: unsentKey, userId: uid)
    }

    /// Past the window: the line asks before it goes.
    func asksFirst(_ message: ChatMessage) -> Bool {
        guard let since = message.offlineSince else { return false }
        return now().timeIntervalSince(since) > Self.sendsItselfWithin
    }

    /// A send that found no internet: the line is kept as waiting, from the first time it failed.
    func waitOffline(_ api: APIClient, line id: UUID?, cid: String, clientMsgID: String) {
        guard let id, let idx = messages.firstIndex(where: { $0.id == id }) else { return }
        let key = messages[idx].clientMsgId ?? clientMsgID
        var lines = Self.unsent(api)
        // Tried again and still offline: the window runs from the first time.
        let since = lines.first { $0.clientMsgId == key }?.since ?? messages[idx].offlineSince ?? now()
        messages[idx].offlineSince = since
        lines.removeAll { $0.clientMsgId == key }
        lines.append(UnsentLine(cid: cid, clientMsgId: key, text: messages[idx].text, since: since))
        Self.keepUnsent(lines, api)
    }

    /// Its reply came, or the server refused it: it is not waiting any more.
    func forgetUnsent(_ api: APIClient, _ ids: String?...) {
        let gone = Set(ids.compactMap { $0 })
        let lines = Self.unsent(api)
        guard lines.contains(where: { gone.contains($0.clientMsgId) }) else { return }
        Self.keepUnsent(lines.filter { !gone.contains($0.clientMsgId) }, api)
    }

    /// The conversation just opened: its waiting lines are shown as waiting, the server's copy
    /// not having them (or not their reply).
    func showUnsent(_ api: APIClient, cid: String) {
        for line in Self.unsent(api) where line.cid == cid {
            if let idx = messages.firstIndex(where: { $0.clientMsgId == line.clientMsgId }) {
                messages[idx].failed = true
                messages[idx].offlineSince = line.since
            } else {
                var shown = ChatMessage(role: "user", text: line.text, clientMsgId: line.clientMsgId)
                shown.failed = true
                shown.offlineSince = line.since
                messages.append(shown)
            }
        }
    }

    /// The connection is back (or the app, or this chat): each waiting line of the conversation on
    /// screen, still inside the window, goes again as itself, oldest first. One pass at a time.
    func lineIsBack(api: APIClient) async {
        guard !sendingWaiting, !replying, !stopping, let cid = currentID else { return }
        sendingWaiting = true
        defer { sendingWaiting = false }
        let due = Self.unsent(api).filter { $0.cid == cid }.sorted { $0.since < $1.since }
        for line in due {
            guard let message = messages.first(where: { $0.clientMsgId == line.clientMsgId && $0.failed }),
                  !asksFirst(message) else { continue }
            guard await retry(api: api, message) != nil else { return }
        }
    }
}
