import Foundation
import SwiftUI

/// Which conversation is open: the list, opening, a new one, rename and delete, and following a fill.
extension ChatStore {
    /// Called at the top of `bootstrap`. When the account has changed, nothing
    /// on screen or in this store belongs to the one now signed in.
    private func adoptScope(_ api: APIClient) {
        let uid = api.currentUserId ?? ""
        guard uid != userScope else { return }
        userScope = uid
        sendTask?.cancel()
        sendGeneration += 1
        opening += 1
        starting = nil
        isReady = false
        messages = []
        olderFrom = nil
        conversations = []
        currentID = nil
        editing = nil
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
        let opening = starting ?? Task { await resume(api: api) }
        starting = opening
        await opening.value
        if starting == opening { (starting, isReady) = (nil, true) }
    }

    private func resume(api: APIClient) async {
        await loadList(api: api)
        let savedID = UserDefaults.standard.string(forKey: currentKey)
        // A conversation asked for by name (a result on Today) wins over today's latest.
        if requested != nil || currentID != nil { return }
        if let latest = conversations.first, isToday(latest.updatedAt),
           savedID == nil || savedID == latest.id {
            await open(api: api, id: latest.id)
        }
    }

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
        let session = AccountSession.generation
        if let list = try? await api.listConversations(), session == AccountSession.generation {
            // One deleted with «تراجع» still offered stays out until its delete is sent.
            conversations = list.filter { !UndoCenter.shared.hidden.contains($0.id) }
            DiskCache.save(list, key: "chat.list", userId: api.currentUserId)
        }
    }

    /// The server's rows at a time: a shorter list has nothing before it.
    static let listPage = 200

    /// The history's last row is on screen: the ones before it, once.
    func loadOlder(api: APIClient, after id: String) async {
        guard !loadingOlder, conversations.count >= Self.listPage,
              let last = conversations.last, last.id == id else { return }
        loadingOlder = true
        defer { loadingOlder = false }
        guard let older = try? await api.listConversations(before: last.updatedAt) else { return }
        let shown = Set(conversations.map(\.id)).union(UndoCenter.shared.hidden)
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
        var seq: Int?
    }

    func saveLines(_ api: APIClient, id: String) {
        DiskCache.save(messages.map { Line(role: $0.role, text: $0.text, attachments: $0.attachments,
                                           liveJob: $0.liveJob, boards: $0.boards,
                                           parts: $0.parts.filter { !$0.isAction },
                                           clientMsgId: $0.clientMsgId, seq: $0.seq) },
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
        // Opened again while he edits a line: the edit stays on it. Another conversation ends it.
        let edited = id == currentID ? messages.first { $0.id == editing }?.clientMsgId : nil
        if let r = loaded {
            messages = r.messages
            olderFrom = r.next
            saveLines(api, id: id)
        } else if let lines = DiskCache.load([Line].self, key: "chat." + id, userId: api.currentUserId) {
            messages = lines.map { ChatMessage(role: $0.role, text: $0.text, attachments: $0.attachments ?? [],
                                               clientMsgId: $0.clientMsgId, liveJob: $0.liveJob,
                                               boards: $0.boards ?? [], parts: $0.parts ?? [], seq: $0.seq) }
            olderFrom = nil   // offline: what was saved is all there is to show
        } else if Self.unsent(api).contains(where: { $0.cid == id }) {
            messages = []   // never reached the server, nor saved here: only what waits
            olderFrom = nil
        } else {
            return
        }
        showUnsent(api, cid: id)
        errorMessage = ""
        editing = edited.flatMap { line in messages.last { $0.clientMsgId == line }?.id }
        currentID = id
        UserDefaults.standard.set(id, forKey: currentKey)
        await lineIsBack(api: api)
    }

    /// The page before the oldest line shown («رسائل أقدم»), put above it.
    func loadOlderLines(api: APIClient) async {
        guard let id = currentID, let before = olderFrom, !loadingOlderLines else { return }
        loadingOlderLines = true
        defer { loadingOlderLines = false }
        guard let r = try? await api.getConversation(id: id, before: before), id == currentID,
              olderFrom == before else { return }
        messages.insert(contentsOf: r.messages, at: 0)
        olderFrom = r.next
    }

    /// How many of the lines shown come before the server's newest `page` of them: pages loaded
    /// with «رسائل أقدم», and lines that new ones pushed off it. A line said since the chat was
    /// opened has no number yet, so the page's first two are looked for among those by their words.
    static func olderThan(_ page: [ChatMessage], more: Bool, in shown: [ChatMessage]) -> Int {
        guard more, let first = page.first, let from = first.seq else { return 0 }
        let numbered = shown.prefix { ($0.seq ?? Int.max) < from }.count
        guard numbered < shown.count, shown[numbered].seq == nil, page.count > 1 else { return numbered }
        func same(_ a: ChatMessage, _ b: ChatMessage) -> Bool { a.role == b.role && a.text == b.text }
        return shown.indices.dropLast().first {
            $0 >= numbered && same(shown[$0], page[0]) && same(shown[$0 + 1], page[1])
        } ?? numbered
    }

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
              let r = try? await api.getConversation(id: id), id == currentID, !replying else { return false }
        // The server sends its newest page: the lines older than it stay as they are.
        let older = Array(messages.prefix(Self.olderThan(r.messages, more: r.next != nil, in: messages)))
        let shown = Array(messages.dropFirst(older.count))
        // A line that did not go and the server never had is not one still being saved.
        let known = shown.filter { line in
            !line.failed || r.messages.contains { $0.role == line.role && $0.text == line.text }
        }
        guard Self.hasNew(r.messages, shown: known) else { return false }
        // The rows already shown keep their ids: under new ones every row was taken out and put
        // back, and a pull to refresh jittered (11 Dec).
        var fresh = r.messages
        let answered = Set(fresh.compactMap(\.replyTo))
        // Matched by who said what, not by place: a result put under its job's card (below) is
        // not where the server keeps it.
        var used = Set<Int>()
        for i in fresh.indices {
            guard let j = shown.indices.first(where: {
                !used.contains($0) && shown[$0].role == fresh[i].role && shown[$0].text == fresh[i].text
            }) else { continue }
            used.insert(j)
            fresh[i].id = shown[j].id
            // Its buttons too: the history keeps none, and an unused «yes» stays usable.
            if !shown[j].parts.isEmpty { fresh[i].parts = shown[j].parts }
            // And the jobs it started: the history does not keep them, and their cards would go.
            fresh[i].jobs = shown[j].jobs
            if shown[j].failed { keepFailed(shown[j], in: &fresh[i], answered: answered, api) }
        }
        let before = Set(shown.map(\.id))
        if let endedJob, let from = fresh.firstIndex(where: { $0.jobs.contains(endedJob) }),
           let told = fresh.indices.first(where: { !before.contains(fresh[$0].id) && fresh[$0].role == "sandy" }),
           told > from + 1 {
            fresh.insert(fresh.remove(at: told), at: from + 1)
        }
        // What the server never had stays, after what it has.
        let unsent = shown.indices.filter { !used.contains($0) && shown[$0].failed }.map { shown[$0] }
        messages = older + fresh + unsent
        saveLines(api, id: id)
        return true
    }

    /// A line that did not go is still so under the server's copy of it, «أعد المحاولة» and its
    /// photos with it, unless its reply is there: the turn ran after all.
    private func keepFailed(_ line: ChatMessage, in row: inout ChatMessage, answered: Set<String>,
                            _ api: APIClient) {
        let ids = [line.clientMsgId, line.failedSend].compactMap { $0 }
        guard answered.isDisjoint(with: ids) else {
            forgetUnsent(api, line.clientMsgId, line.failedSend)
            return
        }
        row.failed = true
        row.failedSend = line.failedSend
        row.offlineSince = line.offlineSince
        if !line.picks.isEmpty {
            row.attachments = line.attachments
            row.picks = line.picks
        }
    }

    /// A reply still coming belongs to the conversation being left: it stops there and what
    /// arrived is kept in it, as with «stop». Cancelled bare, nothing of it was saved and the
    /// question was left with no answer.
    private func leave(_ api: APIClient) {
        if replying { stop(api: api, leaving: true) } else { sendTask?.cancel() }
    }

    /// محادثة جديدة فورية (كسولة): يصفّي العرض، والإنشاء الفعلي عند أول رسالة.
    func startNew(api: APIClient) {
        leave(api)
        opening += 1
        messages = []
        olderFrom = nil
        editing = nil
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
            icon: "trash", hiding: id,
            undo: { [weak self] in
                guard let self, !self.conversations.contains(where: { $0.id == id }) else { return }
                self.conversations.insert(removed, at: min(idx, self.conversations.count))
            },
            commit: { [weak self] in
                do {
                    try await api.deleteConversation(id: id)
                    Self.forgetUnsent(api, Set(Self.unsent(api).filter { $0.cid == id }.map(\.clientMsgId)))
                } catch where (error as? APIError)?.status != 404 {
                    self?.notChanged(error)
                    if let self, !self.conversations.contains(where: { $0.id == id }) {
                        self.conversations.insert(removed, at: min(idx, self.conversations.count))
                    }
                    return   // back on the list: a reload would still leave it out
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
}
