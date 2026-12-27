import Foundation

// His tables (`api/tables_api.py`, behind the `tables` switch): each one's fields, its rows a
// page at a time, the file, the versions and a step back. Row writes go through the Outbox, so
// a row added offline is sent when the network comes back.

/// One field of a table; `type` is text, number, date, choice or rating.
struct TableField: Codable, Identifiable, Hashable {
    let id: String
    var name: String
    var type: String
    var options: [String]?
    var unit: String?
    var max: Int?
}

/// A field as the app asks for one (its id is the server's to give).
struct NewTableField: Encodable, Hashable {
    var name: String
    var type: String
    var options: [String]?
}

struct SandyTable: Decodable, Identifiable, Hashable {
    let id: String
    var name: String
    var fields: [TableField]
    let keyField: String?
    var rows: Int
    let rev: Int
    let version: Int
    /// The field fixed at the grid's side; nil or empty: the row's number is (the server's
    /// `pinned`: set when he asks, or for a naming field that is plainly a name or a title).
    var pinned: String?

    enum CodingKeys: String, CodingKey {
        case id, name, fields, rows, rev, version, pinned
        case keyField = "key_field"
    }
}

struct TableRow: Codable, Identifiable, Hashable {
    let id: String
    var text: String
    var values: [String: JSONValue]
}

/// A version of the fields kept before a change.
struct TableVersion: Decodable, Hashable, Identifiable {
    let version: Int
    let name: String?
    let fields: [TableField]?
    var id: Int { version }
}

/// A change of the table's name or fields; what is nil stays.
struct TableChange: Encodable {
    var rename: String?
    var addFields: [NewTableField]?
    var renameFields: [FieldRename]?
    var dropFields: [String]?

    struct FieldRename: Encodable { let field: String; let name: String }

    enum CodingKeys: String, CodingKey {
        case rename
        case addFields = "add_fields", renameFields = "rename_fields", dropFields = "drop_fields"
    }
}

private struct TablesResponse: Decodable { let tables: [SandyTable] }
private struct TableResponse: Decodable { let table: SandyTable }
/// One page of a table's rows, the count of all of them, and the cursor of the next page.
struct TableRowsPage: Decodable { let rows: [TableRow]; let count: Int; let next: String? }
private struct TableVersionsResponse: Decodable { let fields: [TableVersion] }
private struct NewTable: Encodable { let id: String; let name: String; let fields: [NewTableField] }
private struct NewRow: Encodable { let id: String; let values: [String: JSONValue] }
private struct RowChange: Encodable { let set: [String: JSONValue] }
private struct DeletedTablesResponse: Decodable {
    struct Row: Decodable { let id: String; let name: String; let rows: Int; let until: String }
    let tables: [Row]
}
private struct RestoreBody: Encodable { let steps: Int }

extension APIClient {
    private func tablePath(_ id: String) -> String { "/api/tables/\(URLEscape.segment(id))" }

    func tables() async throws -> [SandyTable] {
        let r: TablesResponse = try await fetch("/api/tables")
        return r.tables
    }

    func createTable(id: String, name: String, fields: [NewTableField]) async throws -> SandyTable {
        let r: TableResponse = try await fetch("/api/tables", method: "POST",
                                               body: NewTable(id: id, name: name, fields: fields))
        return r.table
    }

    func changeTable(id: String, change: TableChange) async throws -> SandyTable {
        let r: TableResponse = try await fetch(tablePath(id), method: "PATCH", body: change)
        return r.table
    }

    func dropTable(id: String) async throws {
        try await send(tablePath(id), method: "DELETE")
    }

    /// One page of rows (`cursor` from the page before), and the count of all of them.
    func tableRows(id: String, cursor: String? = nil) async throws -> TableRowsPage {
        var path = tablePath(id) + "/rows?limit=100"
        if let cursor { path += "&cursor=\(URLEscape.query(cursor))" }
        return try await fetch(path)
    }

    /// A new row with the phone's own id: sent again, the server gives back the one it made.
    func addTableRow(table: String, id: String, values: [String: JSONValue]) async throws {
        try await Outbox.shared.send(self, tablePath(table) + "/rows", method: "POST",
                                     body: NewRow(id: id, values: values))
    }

    func setTableRow(table: String, row: String, values: [String: JSONValue]) async throws {
        try await Outbox.shared.send(self, tablePath(table) + "/rows/\(URLEscape.segment(row))",
                                     method: "PATCH", body: RowChange(set: values))
    }

    func deleteTableRow(table: String, row: String) async throws {
        try await Outbox.shared.send(self, tablePath(table) + "/rows/\(URLEscape.segment(row))",
                                     method: "DELETE", body: nil)
    }

    /// The table as a CSV file (UTF-8 with a BOM, so Excel opens Arabic right).
    func exportTable(id: String) async throws -> Data {
        try await rawGet(tablePath(id) + "/export?format=csv", timeout: 60)
    }

    func tableVersions(id: String) async throws -> [TableVersion] {
        let r: TableVersionsResponse = try await fetch(tablePath(id) + "/versions")
        return r.fields
    }

    /// The dropped ones that can still come back, newest first.
    func deletedTables() async throws -> [DeletedPage] {
        let r: DeletedTablesResponse = try await fetch("/api/tables/deleted")
        return r.tables.map { DeletedPage(id: $0.id, isTable: true, name: $0.name, count: $0.rows, until: $0.until) }
    }

    /// Back with its rows; sent twice, the second changes nothing.
    func undeleteTable(id: String) async throws {
        try await send(tablePath(id) + "/undelete", method: "POST")
    }

    func restoreTable(id: String, steps: Int = 1) async throws {
        try await send(tablePath(id) + "/restore", method: "POST", body: RestoreBody(steps: steps))
    }
}
