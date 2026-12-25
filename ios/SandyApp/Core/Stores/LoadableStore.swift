import SwiftUI

/// Shared `loading` / `notice` state for the feature list-stores.
@MainActor
class LoadableStore: ObservableObject {
    @Published var loading = false
    /// Sandy-voiced message for the UI (empty = nothing to show).
    @Published var notice = "" { didSet { noticeSets &+= 1 } }
    /// آخر جلب فشل بالاتصال والشاشة بتعرض النسخة المحفوظة.
    @Published var offline = false
    /// في محتوى معروض، فخطأ اتصال بيصير «بدون إنترنت» بدل رسالة خطأ.
    var hasSnapshot = false

    /// A cancelled-and-replaced load must not clear the spinner of the load that replaced it.
    private var loadGeneration = 0
    /// The session the current load began in.
    private var loadSession = AccountSession.generation
    /// The session this store was made in: its rows are that account's.
    private let rowsSession = AccountSession.generation
    /// Changes made on the phone to this store's rows; a load that began before one is
    /// dropped when it lands (its rows are older than what the screen shows).
    private(set) var localEdits = 0
    private var applyingLoad = false
    /// Bumped on every `notice` set: a clear held back by a pull is dropped when a new one came.
    private var noticeSets = 0
    /// `noticeSets` when a pull asked to clear the notice; done when the pull ends.
    private var heldClear: Int?

    /// Pulls to refresh on their way (`View.pullToRefresh`). While one is, the system's
    /// spinner is the only sign: `loading` is not raised and a notice stays where it is
    /// until the answer is in. Raising it there swapped what the screen showed (the empty
    /// state out, a skeleton or spinner in) under his finger, and the content jumped.
    private static var pulls = 0
    private static var held: [LoadableStore] = []
    /// Changes held until the pull on its way has ended and its spinner has gone back up.
    private static var afterPull: [() -> Void] = []

    /// Runs `apply` now, or once the pull on its way is over: numbers that landed mid-pull
    /// re-laid the top of My Life while the spinner was still under his finger.
    static func whenNotPulling(_ apply: @escaping () -> Void) {
        if pulls == 0 && afterPull.isEmpty { apply() } else { afterPull.append(apply) }
    }

    /// Runs `refresh` as a pull: every load begun meanwhile is quiet (see `pulls`).
    static func pulled(_ refresh: () async -> Void) async {
        pulls += 1
        await refresh()
        pulls -= 1
        guard pulls == 0 else { return }
        let stores = held
        held = []
        for store in stores { store.releaseClear() }
        guard !afterPull.isEmpty else { return }
        // The system's spinner takes a moment to go back up after the refresh returns.
        try? await Task.sleep(for: .milliseconds(450))
        guard pulls == 0 else { return }
        let held = afterPull
        afterPull = []
        for apply in held { apply() }
    }

    private func releaseClear() {
        if heldClear == noticeSets { notice = "" }
        heldClear = nil
    }

    /// Still the session this store was made in: after a sign-out or a switch it saves and
    /// publishes nothing (its rows are the account that left).
    var inItsSession: Bool { rowsSession == AccountSession.generation }

    /// Bumps the generation, shows the spinner (not during a pull), returns the load's token.
    func beginLoad() -> Int {
        loadGeneration += 1
        loadSession = AccountSession.generation
        if !loading && Self.pulls == 0 { loading = true }
        return loadGeneration
    }

    /// The newest load, in the session it began in: a reply that lands after a sign-out
    /// or a switch to another account is dropped.
    func isCurrentLoad(_ generation: Int) -> Bool {
        generation == loadGeneration && loadSession == AccountSession.generation
    }

    /// This store's rows changed on the phone (called from their `didSet`).
    func noteEdit() {
        if !applyingLoad { localEdits &+= 1 }
    }

    /// Puts a load's rows in without counting them as a change on the phone.
    func applyLoad(_ change: () -> Void) {
        applyingLoad = true
        change()
        applyingLoad = false
    }

    /// Clears `loading` only if no newer load has started.
    func endLoad(_ generation: Int) {
        if generation == loadGeneration && loading { loading = false }
    }

    func notify(_ key: String) {
        notice = LanguageManager.shared.s(key)
        Announce.say(notice)
        ReviewPrompter.shared.noteError()
    }

    /// Mid-pull the notice goes only when the pull ends with no new one (see `pulls`).
    func clearNotice() {
        guard !notice.isEmpty else { return }
        guard Self.pulls > 0 else { notice = ""; return }
        if heldClear == nil { Self.held.append(self) }
        heldClear = noticeSets
    }

    static func isConnectionError(_ error: Error) -> Bool {
        (error as? APIError)?.kind == .connection || error is URLError
    }

    /// The last saved copy, shown before the first fetch so a tab opens on it offline.
    func restoreSnapshot<T: Decodable>(_ type: T.Type, key: String, api: APIClient, _ show: (T) -> Void) {
        guard !hasSnapshot, let cached = DiskCache.load(type, key: key, userId: api.currentUserId) else { return }
        show(cached)
        hasSnapshot = true
    }

    func saveSnapshot<T: Encodable>(_ value: T, key: String, api: APIClient) {
        DiskCache.save(value, key: key, userId: api.currentUserId)
    }

    func markLoaded() {
        hasSnapshot = true
        if offline { offline = false }
    }

    /// الإلغاء والجلب القديم بيتجاهلوا؛ انقطاع ومعنا محتوى → `offline`؛ غير هيك → `fallback`.
    func failLoad(_ error: Error, generation: Int, fallback: () -> Void) {
        guard !error.isCancellation, isCurrentLoad(generation) else { return }
        if hasSnapshot && Self.isConnectionError(error) {
            offline = true
        } else {
            if offline { offline = false }
            fallback()
        }
    }

    /// A delete with «تراجع»: off the screen now (`remove`), sent with `call` only when the
    /// undo offer ends; undone, or refused by the server, `restore` puts it back. Until the
    /// offer ends a reload leaves the row out (`UndoCenter.hidden`).
    func deleteWithUndo(_ text: String, id: String, remove: () -> Void, restore: @escaping () -> Void,
                        call: @escaping () async throws -> Void) {
        remove()
        UndoCenter.shared.offer(String(format: LanguageManager.shared.s("blocks.deletedToast"), text),
                                icon: "trash", hiding: id, undo: restore,
                                commit: {
                                    await self.inTurn("blocks.errorSave", rollback: restore, call: call).value
                                })
    }

    /// The store's last optimistic call: the next one waits for it.
    private var lastCall: Task<Void, Never>?

    /// `call` once the store's one before it is done. A store's calls leave in the order they
    /// were made, so a quick second change (a save then its «تراجع», an add then its delete) can
    /// never reach the server first and be overwritten by the first.
    @discardableResult
    private func inTurn(_ noticeKey: String, rollback: @escaping () -> Void,
                        call: @escaping () async throws -> Void) -> Task<Void, Never> {
        let before = lastCall
        let mine = Task { @MainActor in
            await before?.value
            await self.attempt(noticeKey, rollback: rollback, call: call)
        }
        lastCall = mine
        return mine
    }

    /// Optimistic mutation: `apply` now, `call` in the background, `rollback` + notice on failure.
    func optimistic(
        _ noticeKey: String,
        apply: () -> Void,
        rollback: @escaping () -> Void,
        call: @escaping () async throws -> Void
    ) {
        apply()
        inTurn(noticeKey, rollback: rollback, call: call)
    }

    /// `call`, then `rollback` + notice on failure.
    func attempt(_ noticeKey: String, rollback: () -> Void,
                 call: () async throws -> Void) async {
        do {
            try await call()
        } catch {
            rollback()
            notify(noticeKey)
        }
    }
}

extension View {
    /// Pull to refresh for every screen: `refresh` runs as `LoadableStore.pulled`, so the
    /// stores it loads keep what is on screen still while the system's spinner shows.
    func pullToRefresh(_ refresh: @escaping @Sendable () async -> Void) -> some View {
        refreshable { await LoadableStore.pulled(refresh) }
    }
}
