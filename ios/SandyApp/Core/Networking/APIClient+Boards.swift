import Foundation

// His pages (`api/boards_api.py`, behind the `boards` switch): the list, one page with each
// piece's data worked out by the server and its stamp (sent back as `If-None-Match`, so an
// unchanged page is a 304), the screen's own changes, the versions, and a button's press. A
// page is made by talk only: there is no call here that makes one.

/// A page in the list: its icon, title and how many pieces.
struct BoardSummary: Codable, Identifiable, Hashable {
    let id: String
    var title: String
    var icon: String?
    var pieces: Int
    var version: Int
}

/// One page as the app draws it: its pieces in order, each with its `data` or its `error`.
struct SandyBoard: Codable, Identifiable, Equatable {
    /// The newest description this app knows how to draw; a newer one shows «update the app».
    static let knownSchema = 1

    let id: String
    var title: String
    var icon: String?
    var schema: Int?
    var version: Int?
    var pieces: [BoardPiece]
    var stamp: String?
}

/// A button as the app shows it: its label and look, never the call behind it.
struct BoardButton: Codable, Equatable {
    let label: String
    var style: String?
}

/// A piece the server could not fill: its sentence in his language.
struct BoardPieceError: Codable, Equatable {
    let code: String
    let message: String
}

/// A piece of a page. A type this app does not know decodes as `.unknown` and shows a small
/// «update the app» card, so a newer server never breaks the page.
struct BoardPiece: Codable, Identifiable, Equatable {
    enum Kind: String, Codable {
        case heading, text, stat, table, list, chart, rating, button, unknown

        init(from decoder: Decoder) throws {
            self = Kind(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
        }
    }

    let id: String
    let type: Kind
    var title: String?
    var text: String?
    var level: Int?
    var unit: String?
    var tone: String?
    var empty: String?
    var style: String?
    var label: String?
    var rowButton: BoardButton?
    var source: BoardSource?
    var data: BoardPieceData?
    var error: BoardPieceError?

    enum CodingKeys: String, CodingKey {
        case id, type, title, text, level, unit, tone, empty, style, label, source, data, error
        case rowButton = "row_button"
    }
}

/// Where a piece reads from, by his names: the app only needs a table's name, to open it whole.
struct BoardSource: Codable, Equatable {
    var table: String?
}

/// What the server worked out for a piece; each type fills its own part.
struct BoardPieceData: Codable, Equatable {
    // stat and rating
    var value: Double?
    var unit: String?
    var alert: Bool?
    var max: Int?
    // table and list
    var columns: [TableField]?
    /// A table's pinned column, when the piece shows it (`SandyTable.pinned`).
    var pinned: String?
    var rows: [TableRow]?
    var items: [BoardItem]?
    var count: Int?
    var more: Int?
    var button: BoardButtonState?
    // chart
    var style: String?
    var x: BoardAxis?
    var y: BoardAxis?
    var points: [BoardPoint]?
    // a task's last result
    var text: String?
    var at: String?
    // button
    var enabled: Bool?
    var why: String?
}

struct BoardButtonState: Codable, Equatable {
    let enabled: Bool
    var why: String?
}

struct BoardItem: Codable, Equatable, Identifiable {
    var key: String?
    let title: String
    var detail: String?
    var at: String?
    var url: String?

    var id: String { (key ?? "") + title + (at ?? "") }

    enum CodingKeys: String, CodingKey {
        case key = "id", title, detail, at, url
    }
}

struct BoardAxis: Codable, Equatable {
    let name: String
    var type: String?
    var unit: String?
}

/// One point of a chart: its place on the x axis as words (a name, a day) and its value.
struct BoardPoint: Codable, Equatable {
    let x: String
    let y: Double

    enum CodingKeys: String, CodingKey { case x, y }

    init(x: String, y: Double) {
        self.x = x
        self.y = y
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        switch try c.decode(JSONValue.self, forKey: .x) {
        case .string(let s): x = s
        case .number(let n): x = n == n.rounded() && abs(n) < 1e15 ? String(Int(n)) : String(n)
        case .bool(let b): x = b ? "✓" : ""
        default: x = ""
        }
        y = try c.decode(Double.self, forKey: .y)
    }
}

/// A version kept of a page.
struct BoardVersion: Decodable, Identifiable, Hashable {
    let version: Int
    var title: String?
    var reason: String?
    var restoredFrom: Int?
    var pieces: Int
    var at: String?
    var id: Int { version }

    enum CodingKeys: String, CodingKey {
        case version, title, reason, pieces, at
        case restoredFrom = "restored_from"
    }
}

/// The screen's change to a page: its title, icon, order or pieces taken off. What is nil stays.
struct BoardChange: Encodable {
    var title: String?
    var icon: String?
    var order: [String]?
    var drop: [String]?
}

/// What a press came to: done (with its words and maybe an «undo»), held for his yes (its
/// question), or still running; with the page as it is now when it ran.
struct BoardPress: Decodable {
    var done: Bool?
    var held: Bool?
    var running: Bool?
    var press: String?
    var question: String?
    var reply: String?
    var undo: UndoOffer?
    var board: SandyBoard?
}

/// An «undo» the server offers (`POST /api/undo` with its turn).
struct UndoOffer: Decodable, Equatable {
    let turn: String
    let label: String

    var asChat: ChatUndo { ChatUndo(turn: turn, label: label) }
}

private struct BoardsResponse: Decodable { let boards: [BoardSummary] }
private struct BoardResponse: Decodable { let board: SandyBoard; var undo: UndoOffer? }
private struct BoardVersionsResponse: Decodable { let versions: [BoardVersion] }
private struct UndoResponse: Decodable { var undo: UndoOffer? }
private struct DeletedBoardsResponse: Decodable {
    struct Row: Decodable { let id: String; let title: String; let icon: String?; let pieces: Int; let until: String }
    let boards: [Row]
}
private struct RestoreTo: Encodable { let version: Int }
private struct PressBody: Encodable { let press: String; let piece: String; let row: String?; let version: Int? }

extension APIClient {
    private func boardPath(_ id: String) -> String { "/api/boards/\(URLEscape.segment(id))" }

    func boards() async throws -> [BoardSummary] {
        let r: BoardsResponse = try await fetch("/api/boards")
        return r.boards
    }

    /// The page, or nil when it is the same as `stamp` (the server's 304).
    func board(id: String, stamp: String?) async throws -> SandyBoard? {
        let got: (value: BoardResponse, etag: String?)? = try await fetchIfChanged(
            boardPath(id), etag: stamp.map { "\"\($0)\"" })
        return got?.value.board
    }

    /// An older version, read only, with today's data.
    func boardVersion(id: String, version: Int) async throws -> SandyBoard {
        let r: BoardResponse = try await fetch(boardPath(id) + "/versions/\(version)")
        return r.board
    }

    func boardVersions(id: String) async throws -> [BoardVersion] {
        let r: BoardVersionsResponse = try await fetch(boardPath(id) + "/versions")
        return r.versions
    }

    func changeBoard(id: String, change: BoardChange) async throws -> (board: SandyBoard, undo: UndoOffer?) {
        let r: BoardResponse = try await fetch(boardPath(id), method: "PATCH", body: change)
        return (r.board, r.undo)
    }

    func deleteBoard(id: String) async throws -> UndoOffer? {
        let r: UndoResponse = try await fetch(boardPath(id), method: "DELETE")
        return r.undo
    }

    /// The deleted ones that can still come back, newest first.
    func deletedBoards() async throws -> [DeletedPage] {
        let r: DeletedBoardsResponse = try await fetch("/api/boards/deleted")
        return r.boards.map {
            DeletedPage(id: $0.id, isTable: false, name: $0.title, count: $0.pieces, icon: $0.icon, until: $0.until)
        }
    }

    /// Back as it was; sent twice, the second changes nothing.
    func undeleteBoard(id: String) async throws {
        try await send(boardPath(id) + "/undelete", method: "POST")
    }

    func restoreBoard(id: String, version: Int) async throws -> (board: SandyBoard, undo: UndoOffer?) {
        let r: BoardResponse = try await fetch(boardPath(id) + "/restore", method: "POST",
                                               body: RestoreTo(version: version))
        return (r.board, r.undo)
    }

    /// A button pressed: `press` is the phone's id for it, so a resend runs nothing twice;
    /// `version` is the page he saw, so a button whose meaning changed since is refused.
    func pressBoard(id: String, press: String, piece: String, row: String?, version: Int?) async throws -> BoardPress {
        try await fetch(boardPath(id) + "/press", method: "POST",
                        body: PressBody(press: press, piece: piece, row: row, version: version))
    }

    /// His yes or no to a press that asked first.
    func answerPress(id: String, press: String, yes: Bool) async throws -> BoardPress {
        try await fetch(boardPath(id) + "/press/\(URLEscape.segment(press))/\(yes ? "yes" : "no")",
                        method: "POST", body: [String: String]())
    }
}
