import Combine
import SwiftUI

// MARK: - The log

/// The log: everything that happened, newest first, optionally one kind.
@MainActor
final class LogStore: LoadableStore {
    private static let live = LiveStores<LogStore>()

    @Published var entries: [LogEntry] = [] { didSet { noteEdit(); saveEntries() } }
    /// What the server found for a search or a picked day, over the whole log (older than
    /// `entries` reaches); nil while there is none. Edits and deletes reach it too.
    @Published var found: [LogEntry]?
    @Published var kind: String? {
        didSet { if kind != oldValue { restored = false; hasOlder = false } }
    }
    /// The log goes further back than the rows here.
    @Published private(set) var hasOlder = false
    static let page = 200
    private var userId: String?
    private var restored = false

    init(kind: String? = nil) {
        self.kind = kind
        super.init()
        Self.live.add(self)
    }

    private static func key(_ kind: String?) -> String { "entries.\(kind ?? "all")" }

    private func restore(_ api: APIClient) {
        guard !restored else { return }
        userId = api.currentUserId
        restored = true
        entries = DiskCache.load([LogEntry].self, key: Self.key(kind), userId: userId) ?? []
        hasSnapshot = !entries.isEmpty
    }

    private func saveEntries() {
        guard restored, inItsSession else { return }
        DiskCache.save(entries, key: Self.key(kind), userId: userId)
    }

    func load(api: APIClient) async {
        restore(api)
        await loadRows(api: api, { try await api.entries(kind: kind, limit: Self.page) }, apply: { rows in
            let hidden = UndoCenter.shared.hidden
            hasOlder = rows.count >= Self.page
            applyLoad { entries = rows.filter { !hidden.contains($0.id) } }
        }, loaded: {
            if kind == nil { SpotlightIndexer.indexEntries(entries) }
        })
    }

    /// The page before the oldest row here, under it.
    func loadOlder(api: APIClient) async {
        guard let oldest = NotificationManager.parseISO(entries.last?.at) else { return }
        let asked = kind
        // A second later than it, whole seconds being what is sent: the rows beside it come too.
        guard let rows = try? await api.entries(kind: asked, limit: Self.page,
                                                until: oldest.addingTimeInterval(1)) else {
            notify("blocks.errorLoad")
            return
        }
        guard asked == kind else { return }
        let here = Set(entries.map(\.id)).union(UndoCenter.shared.hidden)
        let older = rows.filter { !here.contains($0.id) }
        hasOlder = rows.count >= Self.page && !older.isEmpty
        applyLoad { entries += older }
    }

    /// Every copy an entry of `kind` belongs in: that kind's, and "all" (which leaves
    /// chat summaries out).
    private static func everywhere(kind: String, userId: String?,
                                   _ change: (inout [LogEntry]) -> Void) {
        for filter in [kind, nil] where filter != nil || kind != "summary" {
            editCopies(live.all.filter { $0.kind == filter && $0.restored }, rows: \.entries,
                       key: key(filter), userId: userId, change)
        }
    }

    /// Entries made on the phone, with when; My Life adds the ones newer than its numbers.
    private static var made: [(at: Date, entry: LogEntry)] = []
    /// Those taken off the screen since (deleted, or refused): not counted, and counted again
    /// when «تراجع» brings them back.
    private static var gone: Set<String> = []

    static func madeSince(_ date: Date) -> [LogEntry] {
        made.filter { $0.at > date && !gone.contains($0.entry.id) }.map(\.entry)
    }

    static func noteMade(_ entry: LogEntry) {
        made.append((Date(), entry))
    }

    static func forgetMade() {
        made = []
        gone = []
    }

    static func addEverywhere(_ entry: LogEntry, userId: String?) {
        gone.remove(entry.id)
        everywhere(kind: entry.kind, userId: userId) { rows in
            guard !rows.contains(where: { $0.id == entry.id }) else { return }
            rows.insert(entry, at: 0)
            rows.sort {
                (NotificationManager.parseISO($0.at ?? "") ?? .distantPast)
                    > (NotificationManager.parseISO($1.at ?? "") ?? .distantPast)
            }
        }
    }

    static func removeEverywhere(_ id: String, kind: String, userId: String?) {
        if made.contains(where: { $0.entry.id == id }) { gone.insert(id) }
        everywhere(kind: kind, userId: userId) { $0.removeAll { $0.id == id } }
        for store in live.all { store.found?.removeAll { $0.id == id } }
    }

    private static func replaceEverywhere(_ entry: LogEntry, userId: String?) {
        if let i = made.firstIndex(where: { $0.entry.id == entry.id }) { made[i].entry = entry }
        let put: (inout [LogEntry]) -> Void = { rows in
            if let i = rows.firstIndex(where: { $0.id == entry.id }) { rows[i] = entry }
        }
        everywhere(kind: entry.kind, userId: userId, put)
        for store in live.all {
            guard var rows = store.found else { continue }
            put(&rows)
            store.found = rows
        }
    }

    func add(api: APIClient, kind: String, text: String, amount: Double?, currency: String? = nil,
             category: String? = nil, at: Date? = nil) async -> Bool {
        restore(api)
        var data: [String: JSONValue] = [:]
        if let amount { data["amount"] = .number(amount) }
        if kind == "expense", amount != nil, let currency { data["currency"] = .string(currency) }
        if kind == "expense", let category { data["category"] = .string(category) }
        let entry = LogEntry(id: ClientID.make(), kind: kind, text: text,
                             at: isoOut.string(from: at ?? Date()), data: data.isEmpty ? nil : data)
        Self.noteMade(entry)
        if kind == "expense", let amount {
            let life = LifeStatsStore.shared
            if let currency { life.firstCurrency(currency) }
            if entry.isIn(life.stats.currency) { life.checkBudget(adding: amount) }
        }
        optimistic("blocks.errorSave",
                   apply: { Self.addEverywhere(entry, userId: self.userId) },
                   rollback: { Self.removeEverywhere(entry.id, kind: kind, userId: self.userId) },
                   call: { try await api.addEntry(id: entry.id, kind: kind, text: text, data: entry.data, at: at) })
        return true
    }

    /// Edit text, amount or time; the amount goes into a copy of the row's data.
    func update(api: APIClient, _ entry: LogEntry, text: String, amount: Double?, category: String? = nil,
                at: Date) {
        // A row found by search may be older than the newest rows the phone holds.
        let old = entries.first { $0.id == entry.id } ?? found?.first { $0.id == entry.id } ?? entry
        var new = old
        new.text = text
        var data: [String: JSONValue]?
        if entry.kind == "expense" {
            var d = old.data ?? [:]
            d["amount"] = amount.map { JSONValue.number($0) }
            d["category"] = category.map { JSONValue.string($0) }
            data = d
            new.data = d
        }
        let moved = NotificationManager.parseISO(old.at ?? "").map { abs($0.timeIntervalSince(at)) >= 60 } ?? true
        if moved { new.at = isoOut.string(from: at) }
        optimistic("blocks.errorSave",
                   apply: { Self.replaceEverywhere(new, userId: self.userId) },
                   rollback: { Self.replaceEverywhere(old, userId: self.userId) },
                   call: { try await api.updateEntry(id: entry.id, text: text == old.text ? nil : text,
                                                     data: data, at: moved ? at : nil) })
    }

    func delete(api: APIClient, _ entry: LogEntry) {
        deleteWithUndo(entry.text, id: entry.id,
                       remove: { Self.removeEverywhere(entry.id, kind: entry.kind, userId: self.userId) },
                       restore: { Self.addEverywhere(entry, userId: self.userId) },
                       call: { try await api.deleteEntry(id: entry.id) })
    }
}
