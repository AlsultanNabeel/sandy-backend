import Combine
import SwiftUI

// The block stores. Each one shows its last copy at once (from disk), applies every change
// on the phone first and saves it, and sends it through the outbox. A change made in one
// screen reaches every other copy of the same rows: the stores showing them now, or their
// file on disk. So with no network every tab still opens on the latest state.

/// The kinds table from the server, shared: it decides which lists, log kinds and labels
/// the screens show. Kept on disk so the screens have their names offline.
@MainActor
final class KindsStore: ObservableObject {
    static let shared = KindsStore()
    @Published private(set) var kinds: [BlockKind] = []
    /// Fetched from the server this session: every screen asks, one fetch answers.
    private var fetched = false

    func load(api: APIClient) async {
        if kinds.isEmpty, let cached = DiskCache.load([BlockKind].self, key: "kinds",
                                                      userId: api.currentUserId) {
            kinds = cached
        }
        guard !fetched, let loaded = try? await api.blockKinds(), !loaded.isEmpty else { return }
        fetched = true
        kinds = loaded
        DiskCache.save(loaded, key: "kinds", userId: api.currentUserId)
    }

    /// Lists the user sees; the `project:` family is not a list of its own.
    var lists: [BlockKind] { kinds.filter { $0.block == .list && $0.prefix != true } }
    /// Log kinds the user adds by hand; chat summaries are Sandy's, not the user's.
    var logKinds: [BlockKind] { kinds.filter { $0.block == .log && $0.name != "summary" } }

    func kind(_ name: String, _ block: BlockType) -> BlockKind? {
        kinds.first { $0.name == name && $0.block == block }
    }

    /// The kind, or a bare one named after it when the table has not loaded yet
    /// (a notification can open a screen before the first fetch).
    func kindOrBare(_ name: String, _ block: BlockType) -> BlockKind {
        kind(name, block) ?? BlockKind(name: name, block: block, labels: [:],
                                       icon: "circle", prefix: false)
    }
}

/// The stores alive right now, held weakly.
@MainActor
final class LiveStores<S: AnyObject> {
    private struct Box { weak var store: S? }
    private var boxes: [Box] = []

    func add(_ store: S) {
        boxes.removeAll { $0.store == nil }
        boxes.append(Box(store: store))
    }

    var all: [S] { boxes.compactMap(\.store) }
}

/// Rows of one cached list: edits the stores showing it, else its file on disk.
@MainActor
func editCopies<S: AnyObject, T: Codable>(
    _ stores: [S], rows: ReferenceWritableKeyPath<S, [T]>, key: String, userId: String?,
    _ change: (inout [T]) -> Void
) {
    if stores.isEmpty {
        guard var cached = DiskCache.load([T].self, key: key, userId: userId) else { return }
        change(&cached)
        DiskCache.save(cached, key: key, userId: userId)
    } else {
        for store in stores { change(&store[keyPath: rows]) }
    }
}

let isoOut = ISO8601DateFormatter()

/// Local day string, the habit check-in's `date`.
let dayFormat: DateFormatter = {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "yyyy-MM-dd"
    return f
}()

extension LoadableStore {
    /// A block list's load: his queued writes go up first (offline while any is left), then
    /// `fetch`; its rows are applied only when no newer load or edit came meanwhile, and
    /// `loaded` runs once they are.
    func loadRows<T>(api: APIClient, _ fetch: () async throws -> T,
                     apply: (T) -> Void, loaded: () -> Void) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        await Outbox.shared.drain(api)
        guard Outbox.shared.isEmpty else { offline = true; return }
        let edits = localEdits
        do {
            let rows = try await fetch()
            guard isCurrentLoad(gen), edits == localEdits else { return }
            apply(rows)
            markLoaded()
            loaded()
        } catch {
            failLoad(error, generation: gen) { notify("blocks.errorLoad") }
        }
    }
}
