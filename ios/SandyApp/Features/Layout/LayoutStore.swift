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

    func cached(userId: String?) -> LayoutDocument? {
        DiskCache.load(LayoutDocument.self, key: Self.key, userId: userId)
    }

    func keep(_ doc: LayoutDocument, userId: String?) {
        DiskCache.save(doc, key: Self.key, userId: userId)
    }
}

/// His whole arrangement on the phone: opens on the copy on disk, then the server's. An edit
/// shows at once and goes out a moment later as one save (a burst of edits is one request); the
/// server's clean copy with its new revision is what stays. A 409 (changed by talk or on another
/// phone meanwhile) takes the server's copy. Not observed by any view: views observe a page.
@MainActor
final class LayoutStore {
    static let shared = LayoutStore()

    private(set) var doc: LayoutDocument = .initial
    private var models: [String: PageModel] = [:]
    private let repository = LayoutRepository()
    private var saving: Task<Void, Never>?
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
            }
        }
        let began = edits
        guard let got = try? await api.layout(), inSession, began == edits, saving == nil else { return }
        show(got.sanitized())
        await repository.keep(got, userId: userId)
    }

    /// An edit from the editor: shown now, saved shortly.
    func commit(_ new: LayoutDocument, api: APIClient) {
        edits += 1
        show(new)
        let userId = api.currentUserId
        Task { await repository.keep(new, userId: userId) }
        saving?.cancel()
        saving = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(400))
            guard !Task.isCancelled else { return }
            await self?.save(api: api)
        }
    }

    private func save(api: APIClient) async {
        let sending = doc
        do {
            let got = try await api.saveLayout(sending)
            guard inSession else { return }
            saving = nil
            if doc == sending {
                show(got.sanitized())
                await repository.keep(got, userId: api.currentUserId)
            } else {
                // He changed more while it was on its way: send that from the new revision.
                var next = doc
                next.rev = got.rev
                commit(next, api: api)
            }
        } catch let error as APIError where error.status == 409 {
            saving = nil
            NoticeCenter.shared.post(LanguageManager.shared.s("layout.changedElsewhere"))
            edits += 1
            await load(api: api)
        } catch {
            saving = nil
            guard !error.isCancellation else { return }
            NoticeCenter.shared.post(LanguageManager.shared.s("layout.saveFailed"))
        }
    }

    /// Signed out: the next account starts from the pages as they start.
    func reset() {
        saving?.cancel()
        saving = nil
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
