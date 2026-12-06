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
    @Published var rows: [TableRow] = []
    @Published var count = 0
    private var next: String?
    private var openID: String?

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let found = try await api.tables()
            guard isCurrentLoad(gen) else { return }
            tables = found
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("tables.loadFailed") }
        }
    }

    /// One table's rows from the first page.
    func open(_ id: String, api: APIClient) async {
        openID = id
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            await Outbox.shared.drain(api)
            let page = try await api.tableRows(id: id)
            guard isCurrentLoad(gen), openID == id else { return }
            rows = page.rows
            count = page.count
            next = page.next
        } catch {
            failLoad(error, generation: gen) { notify("tables.loadFailed") }
        }
    }

    var hasMore: Bool { next != nil }

    func more(api: APIClient) async {
        guard let id = openID, let cursor = next else { return }
        next = nil
        if let page = try? await api.tableRows(id: id, cursor: cursor), openID == id {
            rows += page.rows.filter { r in !rows.contains { $0.id == r.id } }
            next = page.next
        }
    }

    func table(_ id: String) -> SandyTable? { tables.first { $0.id == id } }

    /// Made from the screen (the screen is his yes); the phone's id makes a resend harmless.
    func create(name: String, fields: [NewTableField], api: APIClient) async -> SandyTable? {
        clearNotice()
        do {
            let made = try await api.createTable(id: Self.newID(), name: name, fields: fields)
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

    func drop(_ id: String, api: APIClient) async {
        clearNotice()
        do {
            try await api.dropTable(id: id)
            tables.removeAll { $0.id == id }
        } catch {
            notify("tables.saveFailed")
        }
    }

    /// A new row or a change to one: on the screen now, sent through the Outbox.
    func save(table: String, row: TableRow?, values: [String: JSONValue], api: APIClient) async {
        clearNotice()
        let before = rows
        let key = self.table(table)?.keyField ?? ""
        let text = values[key].map(Self.plain) ?? row?.text ?? ""
        if let row, let i = rows.firstIndex(where: { $0.id == row.id }) {
            rows[i].values.merge(values) { _, new in new }
            rows[i].text = text
        } else {
            rows.append(TableRow(id: Self.newID(), text: text, values: values))
            count += 1
        }
        do {
            if let row {
                try await api.setTableRow(table: table, row: row.id, values: values)
            } else if let made = rows.last {
                try await api.addTableRow(table: table, id: made.id, values: values)
            }
        } catch let error as APIError {
            rows = before
            notice = error.message
        } catch {
            rows = before
            notify("tables.saveFailed")
        }
    }

    func delete(table: String, row: TableRow, api: APIClient) async {
        clearNotice()
        let before = rows
        rows.removeAll { $0.id == row.id }
        count = max(0, count - 1)
        do {
            try await api.deleteTableRow(table: table, row: row.id)
        } catch {
            rows = before
            count += 1
            notify("tables.saveFailed")
        }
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

    static func newID() -> String { UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased() }
}
