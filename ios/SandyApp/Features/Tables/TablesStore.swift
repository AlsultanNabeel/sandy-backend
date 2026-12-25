import SwiftUI

/// Who sees his tables: an account the server turned `tables` on for (`SANDY_FLAGS`).
enum TablesAccess {
    static let flag = "tables"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// His tables, one table's rows, and every change to them (`APIClient+Tables`). Row writes are
/// shown at once and go through the Outbox; one the server refuses is put back with its words.
@MainActor
final class TablesStore: LoadableStore {
    @Published var tables: [SandyTable] = []
    @Published var rows: [TableRow] = [] { didSet { noteEdit() } }
    /// The next page did not come: the end of the list offers it again.
    @Published private(set) var moreFailed = false
    @Published private var next: String?
    private var openID: String?
    private var loadingMore = false

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let found = try await api.tables()
            guard isCurrentLoad(gen) else { return }
            // One removed with «تراجع» still offered stays out until its delete is sent.
            tables = found.filter { !UndoCenter.shared.hidden.contains($0.id) }
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("tables.loadFailed") }
        }
    }

    /// One table's rows from the first page.
    func open(_ id: String, api: APIClient) async {
        if openID != id {
            // Another table's rows never stand under this one's columns.
            openID = id
            applyLoad { rows = [] }
            next = nil
        }
        moreFailed = false
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            var page: TableRowsPage
            var edits: Int
            repeat {
                await Outbox.shared.drain(api)
                // Unsent changes wait: the rows on the phone are the newer copy.
                guard Outbox.shared.isEmpty || rows.isEmpty else { offline = true; return }
                edits = localEdits
                page = try await api.tableRows(id: id)
                guard isCurrentLoad(gen), openID == id else { return }
                // Changed on the phone while it was on its way: read again, with the change in it.
            } while edits != localEdits
            // A row deleted with «تراجع» still offered stays out until its delete is sent.
            applyLoad { rows = page.rows.filter { !UndoCenter.shared.hidden.contains($0.id) } }
            next = page.next
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("tables.loadFailed") }
        }
    }

    var hasMore: Bool { next != nil }

    func more(api: APIClient) async {
        guard let id = openID, let cursor = next, !loadingMore else { return }
        loadingMore = true
        moreFailed = false
        defer { loadingMore = false }
        do {
            let page = try await api.tableRows(id: id, cursor: cursor)
            // Opened again, or another table, meanwhile: this page is of the list before.
            guard openID == id, next == cursor else { return }
            let have = Set(rows.map(\.id))
            applyLoad {
                rows += page.rows.filter { !have.contains($0.id) && !UndoCenter.shared.hidden.contains($0.id) }
            }
            next = page.next
        } catch {
            if openID == id, next == cursor, !error.isCancellation { moreFailed = true }
        }
    }

    /// Every page left, for a search or a sort: they look in all the rows, not the first hundred.
    func all(api: APIClient) async {
        while next != nil, !moreFailed, !Task.isCancelled {
            let before = next
            await more(api: api)
            // Another caller's page is on its way.
            if next == before { try? await Task.sleep(for: .milliseconds(100)) }
        }
    }

    func table(_ id: String) -> SandyTable? { tables.first { $0.id == id } }

    /// Made from the screen (the screen is his yes); the phone's id makes a resend harmless.
    func create(name: String, fields: [NewTableField], api: APIClient) async -> SandyTable? {
        clearNotice()
        do {
            let made = try await api.createTable(id: ClientID.make(), name: name, fields: fields)
            tables.append(made)
            return made
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("tables.saveFailed")
        }
        return nil
    }

    func change(_ id: String, _ change: TableChange, api: APIClient) async -> Bool {
        clearNotice()
        do {
            let after = try await api.changeTable(id: id, change: change)
            if let i = tables.firstIndex(where: { $0.id == id }) { tables[i] = after }
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("tables.saveFailed")
        }
        return false
    }

    /// Gone at once with «تراجع» on the bar; the server hears of it when the offer ends
    /// (`deleteWithUndo`; it keeps a dropped table seven days for a «تراجعي» by talk too).
    func drop(_ table: SandyTable, api: APIClient) {
        clearNotice()
        let idx = tables.firstIndex { $0.id == table.id } ?? 0
        deleteWithUndo(table.name, id: table.id,
                       remove: { self.tables.removeAll { $0.id == table.id } },
                       restore: {
                           guard !self.tables.contains(where: { $0.id == table.id }) else { return }
                           self.tables.insert(table, at: min(idx, self.tables.count))
                       },
                       call: { try await api.dropTable(id: table.id) })
    }

    /// A new row or a change to one: on the screen now, sent through the Outbox. Refused, only
    /// what it changed goes back: other rows may have changed since.
    func save(table: String, row: TableRow?, values: [String: JSONValue], api: APIClient) async {
        clearNotice()
        let key = self.table(table)?.keyField ?? ""
        let text = values[key].map(Self.plain) ?? row?.text ?? ""
        let id = row?.id ?? ClientID.make()
        let old = rows.first { $0.id == id }
        if let i = rows.firstIndex(where: { $0.id == id }) {
            rows[i].values.merge(values) { _, new in new }
            rows[i].text = text
        } else if row == nil {
            rows.append(TableRow(id: id, text: text, values: values))
        }
        do {
            if row != nil {
                try await api.setTableRow(table: table, row: id, values: values)
            } else {
                try await api.addTableRow(table: table, id: id, values: values)
            }
        } catch {
            if let old, let i = rows.firstIndex(where: { $0.id == id }) {
                for field in values.keys { rows[i].values[field] = old.values[field] }
                rows[i].text = old.text
            } else if row == nil {
                rows.removeAll { $0.id == id }
            }
            if let refused = error as? APIError { notice = refused.message } else { notify("tables.saveFailed") }
        }
    }

    /// Gone at once with «تراجع» on the bar; the server hears of it when the offer ends.
    /// `label` is what the bar calls it (the row's title).
    func delete(table: String, row: TableRow, label: String, api: APIClient) {
        guard let idx = rows.firstIndex(where: { $0.id == row.id }) else { return }
        clearNotice()
        deleteWithUndo(label, id: row.id,
                       remove: {
                           self.rows.remove(at: idx)
                       },
                       restore: {
                           guard !self.rows.contains(where: { $0.id == row.id }) else { return }
                           self.rows.insert(row, at: min(idx, self.rows.count))
                       },
                       call: { try await api.deleteTableRow(table: table, row: row.id) })
    }

    func restore(_ id: String, api: APIClient) async {
        clearNotice()
        do {
            try await api.restoreTable(id: id)
            await load(api: api)
            await open(id, api: api)
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("tables.saveFailed")
        }
    }

    /// A value as the cell shows it.
    static func plain(_ value: JSONValue) -> String {
        switch value {
        case .string(let s): return s
        case .number(let n): return n == n.rounded() ? AppLocale.number(Int(n)) : AppLocale.number(n)
        case .bool(let b): return b ? "✓" : ""
        case .array(let a): return a.map(plain).joined(separator: ", ")
        case .object, .null: return ""
        }
    }

    /// A value as its field shows it: a number with its unit after a space that never breaks
    /// («٥٠ جنيه», "50 EGP"), a date in the app's language, a rating as stars.
    static func shown(_ value: JSONValue, field: TableField) -> String {
        switch (field.type, value) {
        case (_, .null):
            return ""
        case ("number", .number):
            let unit = (field.unit ?? "").trimmingCharacters(in: .whitespaces)
            return unit.isEmpty ? plain(value) : plain(value) + "\u{00A0}" + unit
        case ("date", .string(let day)):
            guard let d = isoDay.date(from: day) else { return day }
            return AppLocale.dateTime(d, dateStyle: .medium, timeStyle: .none)
        case ("rating", .number(let n)):
            return String(repeating: "★", count: Swift.max(0, Int(n)))
        default:
            return plain(value)
        }
    }

    /// A card's title: its naming field, or, when that is empty, the first filled field after it,
    /// a choice (the category) before a text, a number or a date, with the field it came from (so
    /// the card does not show it twice); «—» when none is filled. A grid's cell never borrows it.
    static func title(_ row: TableRow, in table: SandyTable) -> (text: String, field: String?) {
        let named = row.text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !named.isEmpty { return (named, table.keyField) }
        let others = ["choice", "text", "number", "date"].flatMap { type in
            table.fields.filter { $0.id != table.keyField && $0.type == type }
        }
        for f in others {
            let text = row.values[f.id].map { shown($0, field: f) } ?? ""
            if !text.trimmingCharacters(in: .whitespaces).isEmpty { return (text, f.id) }
        }
        return ("—", nil)
    }

    /// The field fixed at the grid's side: the one the server pinned, if the table has it; nil
    /// when the row's number is.
    static func pinned(in table: SandyTable) -> TableField? {
        guard let id = table.pinned, !id.isEmpty else { return nil }
        return table.fields.first { $0.id == id }
    }

    /// The rows in a field's order, up or down; a row with no value there is always last.
    /// Numbers and ratings by their value, dates by the day, the rest as people read them.
    static func sorted(_ rows: [TableRow], by field: TableField, down: Bool) -> [TableRow] {
        func key(_ row: TableRow) -> JSONValue? {
            guard let v = row.values[field.id], v != .null, !plain(v).isEmpty else { return nil }
            return v
        }
        return rows.sorted { a, b in
            guard let x = key(a) else { return false }
            guard let y = key(b) else { return true }
            let order: ComparisonResult
            if let n = x.number, let m = y.number {
                order = n == m ? .orderedSame : (n < m ? .orderedAscending : .orderedDescending)
            } else {
                order = plain(x).localizedStandardCompare(plain(y))
            }
            return down ? order == .orderedDescending : order == .orderedAscending
        }
    }

    /// The server's day («2026-12-08»), read the same in any language.
    static let isoDay: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()
}
