import SwiftUI

/// One page as a screen draws it. Each screen observes its own page's model, and the store
/// publishes a model only when that page changed (`LayoutDocument.changedPages`), so arranging
/// one page never redraws another (`UI_CUSTOMIZATION.md` 2.1).
@MainActor
final class PageModel: ObservableObject {
    @Published private(set) var page: LayoutPage

    init(page: LayoutPage) { self.page = page }

    fileprivate func show(_ new: LayoutPage) {
        if new != page { page = new }
    }
}

/// The disk side of the layout, off the main thread: decoding and encoding happen here, and the
/// file is written on the cache's own queue. One file per account (`DiskCache`).
actor LayoutRepository {
    private static let key = "layout.v2"
    private static let unsentKey = "layout.unsent"

    func cached(userId: String?) -> LayoutDocument? {
        DiskCache.load(LayoutDocument.self, key: Self.key, userId: userId)
    }

    func keep(_ doc: LayoutDocument, unsent: Bool = false, userId: String?) {
        DiskCache.save(doc, key: Self.key, userId: userId)
        DiskCache.save(unsent, key: Self.unsentKey, userId: userId)
    }

    /// The copy on disk has an arrangement of his the server has not taken yet.
    func isUnsent(userId: String?) -> Bool {
        DiskCache.load(Bool.self, key: Self.unsentKey, userId: userId) ?? false
    }
}

/// His whole arrangement on the phone: opens on the copy on disk, then the server's. An edit
/// shows at once and goes out a moment later as one save (a burst of edits is one request); the
/// server's clean copy with its new revision is what stays. One that did not reach the server
/// (no network) is kept and goes before anything is read. A 409 (changed by talk or on another
/// phone meanwhile) takes the server's copy, and says so. Not observed by any view: views observe a page.
@MainActor
final class LayoutStore {
    static let shared = LayoutStore()

    private(set) var doc: LayoutDocument = .initial
    private var models: [String: PageModel] = [:]
    private let repository = LayoutRepository()
    /// The pause before a save; only it is ever cancelled, never a save on its way.
    private var waiting: Task<Void, Never>?
    private var sending = false
    private var unsent = false
    private var restored = false
    /// Bumped on every edit on the phone: a read that began before one is dropped when it lands.
    private var edits = 0
    private var session = AccountSession.generation

    /// The model for a page; a page that is not there (yet) is an empty one of its kind.
    func model(_ pageID: String) -> PageModel {
        if let model = models[pageID] { return model }
        let model = PageModel(page: page(pageID))
        models[pageID] = model
        return model
    }

    private func page(_ id: String) -> LayoutPage {
        doc.page(id) ?? LayoutPage(id: id, kind: ComponentCatalog.builtinPages.contains(id) ? .builtin : .custom)
    }

    private func show(_ new: LayoutDocument) {
        let changed = new.changedPages(since: doc)
        doc = new
        for id in changed { models[id]?.show(page(id)) }
    }

    private var inSession: Bool { session == AccountSession.generation }

    func load(api: APIClient) async {
        if !inSession { reset() }
        let userId = api.currentUserId
        if !restored {
            restored = true
            if let cached = await repository.cached(userId: userId), inSession, edits == 0 {
                show(cached.sanitized())
                unsent = await repository.isUnsent(userId: userId)
            }
        }
        guard inSession, waiting == nil, !sending else { return }
        if unsent {
            await save(api: api, quiet: true)
            return
        }
        let began = edits
        guard let got = try? await api.layout(), inSession, began == edits, waiting == nil, !sending else { return }
        show(got.sanitized())
        await repository.keep(got, userId: userId)
    }

    /// An edit from the editor: shown now, saved shortly.
    func commit(_ new: LayoutDocument, api: APIClient) {
        edits += 1
        show(new)
        unsent = true
        let userId = api.currentUserId
        Task { await repository.keep(new, unsent: true, userId: userId) }
        waiting?.cancel()
        waiting = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(400))
            guard !Task.isCancelled else { return }
            self?.waiting = nil
            await self?.save(api: api)
        }
    }

    /// `quiet`: a try of its own on opening; it says nothing when there is still no network.
    private func save(api: APIClient, quiet: Bool = false) async {
        // The one on its way sends what changed meanwhile when it lands.
        guard !sending else { return }
        sending = true
        defer { sending = false }
        let sent = doc
        do {
            let got = try await api.saveLayout(sent)
            guard inSession else { return }
            if doc == sent {
                unsent = false
                show(got.sanitized())
                await repository.keep(got, userId: api.currentUserId)
            } else {
                // He changed more while it was on its way: send that from the new revision.
                var next = doc
                next.rev = got.rev
                commit(next, api: api)
            }
        } catch let error as APIError where error.status == 409 {
            guard inSession else { return }
            unsent = false
            NoticeCenter.shared.post(LanguageManager.shared.s("layout.changedElsewhere"))
            edits += 1
            Task { await load(api: api) }   // once this save has ended
        } catch {
            guard inSession, !error.isCancellation else { return }
            let status = (error as? APIError)?.status ?? 0
            if (400..<500).contains(status), ![401, 408, 429].contains(status) {
                // The server will not have it, now or later: it is not sent again.
                unsent = false
                await repository.keep(sent, userId: api.currentUserId)
                NoticeCenter.shared.post(LanguageManager.shared.s("layout.saveFailed"))
            } else if !quiet {
                NoticeCenter.shared.post(LanguageManager.shared.s("layout.keptForLater"))
            }
        }
    }

    /// Signed out: the next account starts from the pages as they start.
    func reset() {
        waiting?.cancel()
        waiting = nil
        unsent = false
        restored = false
        edits = 0
        session = AccountSession.generation
        show(.initial)
    }
}

extension Notification.Name {
    /// The server's silent push `{"sync": "layout"}`: a page was arranged by talk or on another
    /// phone, so the layout is read again.
    static let sandyLayoutChanged = Notification.Name("sandyLayoutChanged")
}
