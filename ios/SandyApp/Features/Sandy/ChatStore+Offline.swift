import Foundation

/// A line written with no internet. It is kept on disk under its account (`unsentKey`), with its
/// own `client_msg_id`, so closing the app loses nothing. When the connection is back within
/// `sendsItselfWithin` it is sent again by itself, as the same message («أعد المحاولة»'s own path:
/// the server answers a turn it already ran from its ledger, never runs it twice); after that
/// it waits for his tap. It is no longer kept once its reply is in, or once the server refused it.
/// Its photos and files go with it; those that never went up are on the phone too and go up first
/// (`ChatStore+Picks.swift`). The ask bar's lines are kept here too, under `askBarCid`, and the bar
/// sends them itself (`askBarDue`).
extension ChatStore {
    /// The one window: back online within it, a line written offline sends itself.
    static let sendsItselfWithin: TimeInterval = 600
    static let unsentKey = "chat.unsent"
    /// The ask bar's lines belong to no conversation.
    static let askBarCid = ""

    struct UnsentLine: Codable, Equatable {
        let cid: String
        let clientMsgId: String
        let text: String
        var attachments: [ChatAttachment]?
        /// Those of them still to go up.
        var picks: [WaitingPick]?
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

    /// A send that found no internet, kept; tried again and still offline, the window runs from
    /// the first time. The time it is waiting from.
    @discardableResult
    static func keepWaiting(_ api: APIClient, cid: String, clientMsgId: String, text: String,
                            attachments: [ChatAttachment] = [], picks: [WaitingPick] = [], since: Date) -> Date {
        var lines = unsent(api)
        let first = lines.first { $0.clientMsgId == clientMsgId }?.since ?? since
        lines.removeAll { $0.clientMsgId == clientMsgId }
        lines.append(UnsentLine(cid: cid, clientMsgId: clientMsgId, text: text,
                                attachments: attachments.isEmpty ? nil : attachments,
                                picks: picks.isEmpty ? nil : picks, since: first))
        keepUnsent(lines, api)
        return first
    }

    /// The ask bar's oldest waiting line, inside the window; those past it are no longer kept and
    /// come back as `expired`, for their words to go back in the field.
    static func askBarDue(_ api: APIClient, now: Date = Date()) -> (due: UnsentLine?, expired: [UnsentLine]) {
        let lines = unsent(api)
        let mine = lines.filter { $0.cid == askBarCid }.sorted { $0.since < $1.since }
        let expired = mine.filter { now.timeIntervalSince($0.since) > sendsItselfWithin }
        if !expired.isEmpty {
            let gone = Set(expired.map(\.clientMsgId))
            keepUnsent(lines.filter { !gone.contains($0.clientMsgId) }, api)
        }
        return (mine.first { now.timeIntervalSince($0.since) <= sendsItselfWithin }, expired)
    }

    /// Its reply came, or the server refused it: it is not waiting any more.
    /// The bytes of what never went up go too, unless another line takes them (`droppingPicks`).
    static func forgetUnsent(_ api: APIClient, _ ids: Set<String>, droppingPicks: Bool = true) {
        let lines = unsent(api)
        let gone = lines.filter { ids.contains($0.clientMsgId) }
        guard !gone.isEmpty else { return }
        if droppingPicks { gone.flatMap { $0.picks ?? [] }.forEach { $0.drop(api) } }
        keepUnsent(lines.filter { !ids.contains($0.clientMsgId) }, api)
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
        messages[idx].offlineSince = Self.keepWaiting(api, cid: cid, clientMsgId: key, text: messages[idx].text,
                                                      attachments: messages[idx].attachments,
                                                      picks: messages[idx].picks,
                                                      since: messages[idx].offlineSince ?? now())
    }

    /// Its reply came, or the server refused it: it is not waiting any more.
    func forgetUnsent(_ api: APIClient, _ ids: String?...) {
        Self.forgetUnsent(api, Set(ids.compactMap { $0 }))
    }

    /// He no longer wants a waiting line: it goes from the chat and from what is kept, never sent.
    func dropWaiting(_ api: APIClient, _ message: ChatMessage) {
        guard !replying, !stopping, let idx = messages.firstIndex(where: { $0.id == message.id }),
              messages[idx].offlineSince != nil else { return }
        let line = messages.remove(at: idx)
        forgetUnsent(api, line.clientMsgId, line.failedSend)
        // The line being edited is gone: what he typed goes as a new one.
        editingLast = false
        errorMessage = ""
        if let cid = currentID { saveLines(api, id: cid) }
    }

    /// The conversation just opened: its waiting lines are shown as waiting, the server's copy
    /// not having them (or not their reply).
    func showUnsent(_ api: APIClient, cid: String) {
        for line in Self.unsent(api) where line.cid == cid {
            if let idx = messages.firstIndex(where: { $0.clientMsgId == line.clientMsgId }) {
                messages[idx].failed = true
                messages[idx].offlineSince = line.since
                if let picks = line.picks {
                    messages[idx].attachments = line.attachments ?? []
                    messages[idx].picks = picks
                }
            } else {
                var shown = ChatMessage(role: "user", text: line.text, attachments: line.attachments ?? [],
                                        picks: line.picks ?? [],
                                        clientMsgId: line.clientMsgId)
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
