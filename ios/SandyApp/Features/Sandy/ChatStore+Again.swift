import Foundation

/// A line or a reply done once more: a failed line sent again, a reply written again, a line of
/// his edited, and what a reply did taken back.
extension ChatStore {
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
        line.offlineSince = nil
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
        case .callout, .chart, .link, .compare, .connect:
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

    /// His last line can always be edited; an older one when it reached the server, which names it
    /// to take back what came after it.
    func canEdit(_ m: ChatMessage) -> Bool {
        guard m.role == "user" else { return false }
        return m.id == lastOfHis || (m.clientMsgId != nil && !m.failed && m.offlineSince == nil)
    }

    /// The line being edited has others of his after it: they go too.
    var editingOlder: Bool { editing != nil && editing != lastOfHis }

    private var lastOfHis: UUID? { messages.last { $0.role == "user" }?.id }

    /// A line of his, edited: it and all that came after it go, the new line is sent in their place.
    /// `adding`: what he picked while editing; `picks`: those of them still to go up.
    func edit(api: APIClient, _ id: UUID, to text: String, adding: [ChatAttachment] = [],
              picks: [WaitingPick] = []) async -> String? {
        guard !sending, !stopping else { return nil }
        guard let idx = messages.firstIndex(where: { $0.id == id }) else {
            // Gone meanwhile (taken back on another device): what he wrote goes as a new line.
            return await send(api: api, text: text, attachments: adding, picks: picks)
        }
        let kept = messages[idx]   // the edit changes the words, not what came with them
        let older = kept.id != lastOfHis
        let (files, waiting) = Self.carried(by: kept, adding: adding, picks: picks)
        let dropped = Array(messages[idx...])
        messages.removeSubrange(idx...)
        errorMessage = ""
        if let cid = currentID {
            guard await rewound(api, cid: cid, keepUser: false, line: kept.clientMsgId, andAfter: older) else {
                messages.append(contentsOf: dropped)
                return nil
            }
            NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
        }
        // The new line takes the old one's place among those that wait, its picks with it. Those
        // after it that still wait are never sent.
        Self.forgetUnsent(api, Set([kept.clientMsgId].compactMap { $0 }), droppingPicks: false)
        Self.forgetUnsent(api, Set(dropped.dropFirst().flatMap { [$0.clientMsgId, $0.failedSend] }.compactMap { $0 }))
        let reply = await send(api: api, text: text, attachments: files, picks: waiting)
        showRewindKept()
        return reply
    }

    private func showRewindKept() {
        guard !rewindKept.isEmpty else { return }
        errorMessage = errorMessage.isEmpty ? rewindKept : rewindKept + "\n" + errorMessage
        Announce.say(rewindKept)
        rewindKept = ""
    }

    /// The last reply dropped on the server; false (with the reason shown) when it was not,
    /// so nothing is answered twice. A stopped turn still running holds it back a moment.
    private func rewound(_ api: APIClient, cid: String, keepUser: Bool, line: String?,
                         andAfter: Bool = false) async -> Bool {
        do {
            rewindKept = try await api.rewindConversation(id: cid, keepUser: keepUser, line: line,
                                                          andAfter: andAfter) ?? ""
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
}
