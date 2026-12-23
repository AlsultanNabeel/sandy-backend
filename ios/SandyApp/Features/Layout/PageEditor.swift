import SwiftUI

/// Customize mode for one page (`UI_CUSTOMIZATION.md` 5.3): a draft of the whole document, so a
/// component can go to another page, with its own undo and redo. Nothing is saved until Done;
/// Cancel throws the draft away. While it is nil the page is drawn exactly as outside editing.
@MainActor
final class PageEditor: ObservableObject {
    let pageID: String
    @Published private(set) var draft: LayoutDocument?
    @Published private(set) var canUndo = false
    @Published private(set) var canRedo = false
    /// The component whose settings sheet is open.
    @Published var settingsFor: LayoutComponent?
    @Published var picking = false
    @Published var managingPages = false
    /// The layout changed (by talk, on another phone) while he was arranging: Done asks which
    /// stays instead of dropping one.
    @Published var changedMeanwhile = false
    private var history = LayoutHistory<LayoutDocument>()
    private var base: LayoutDocument?

    init(pageID: String) { self.pageID = pageID }

    var isEditing: Bool { draft != nil }

    /// The page as the editor shows it, hidden components included.
    var page: LayoutPage? { draft?.page(pageID) }

    func begin() {
        guard draft == nil else { return }
        Haptics.play(.selection)
        history.clear()
        draft = LayoutStore.shared.doc
        base = draft
        refreshButtons()
    }

    func cancel() {
        draft = nil
        base = nil
        history.clear()
        settingsFor = nil
        changedMeanwhile = false
    }

    func done(api: APIClient) {
        guard let draft else { return }
        if draft == base { cancel(); return }
        if LayoutStore.shared.doc != base { changedMeanwhile = true; return }
        LayoutStore.shared.commit(draft, api: api)
        cancel()
    }

    /// His arrangement over what changed meanwhile.
    func keepMine(api: APIClient) {
        guard var mine = draft else { return }
        mine.rev = LayoutStore.shared.doc.rev
        LayoutStore.shared.commit(mine, api: api)
        cancel()
    }

    /// One edit, recorded for undo. An edit the engine refuses changes nothing and says why.
    func edit(_ change: (inout LayoutDocument) throws -> Void) {
        guard var next = draft else { return }
        let before = next
        do {
            try change(&next)
        } catch LayoutError.full {
            NoticeCenter.shared.post(LanguageManager.shared.s("layout.full"))
            return
        } catch {
            NoticeCenter.shared.post(LanguageManager.shared.s("layout.cannot"))
            return
        }
        history.record(before, now: next)
        draft = next
        refreshButtons()
    }

    func undo() {
        guard let now = draft, let back = history.undo(from: now) else { return }
        draft = back
        refreshButtons()
    }

    func redo() {
        guard let now = draft, let forward = history.redo(from: now) else { return }
        draft = forward
        refreshButtons()
    }

    private func refreshButtons() {
        if canUndo != history.canUndo { canUndo = history.canUndo }
        if canRedo != history.canRedo { canRedo = history.canRedo }
    }

    // MARK: The editor's verbs

    /// Drops `moving` where `target` is: before it, or at the end when `target` is nil.
    func drop(_ moving: String, before target: String?) {
        guard moving != target else { return }
        edit { doc in
            guard let page = doc.page(pageID) else { throw LayoutError.noSuchPage(pageID) }
            let rest = page.components.filter { $0.id != moving }
            let index = target.flatMap { t in rest.firstIndex { $0.id == t } } ?? rest.count
            try doc.move(moving, to: pageID, at: index)
        }
    }

    /// One step up or down the page (VoiceOver's move actions).
    func nudge(_ id: String, by step: Int) {
        edit { doc in
            guard let page = doc.page(pageID), let at = page.components.firstIndex(where: { $0.id == id })
            else { throw LayoutError.noSuchComponent(id) }
            try doc.move(id, to: pageID, at: at + step)
        }
    }

    func add(_ component: LayoutComponent) {
        edit { try $0.add(component, to: pageID) }
    }

    func remove(_ id: String) {
        edit { try $0.remove(id) }
    }
}
