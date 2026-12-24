import SwiftUI

/// Who sees his pages: an account the server turned `boards` on for (`SANDY_FLAGS`).
enum BoardsAccess {
    static let flag = "boards"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// A press that waits for his yes: its id and the server's question.
struct BoardQuestion: Identifiable, Equatable {
    let press: String
    let text: String
    var id: String { press }
}

/// His pages, and the one open (`APIClient+Boards`). The open page is asked for again with its
/// stamp, so an unchanged page is a 304 and nothing moves. A page is kept on the phone, so it
/// opens offline on its last copy; its buttons are off then, since a press may ask first or
/// move a device and cannot wait to be sent later.
@MainActor
final class BoardsStore: LoadableStore {
    @Published var boards: [BoardSummary] = []
    @Published var board: SandyBoard?
    @Published var question: BoardQuestion?
    /// The pieces whose press is on its way, so a second tap waits for the first.
    @Published var pressing: Set<String> = []
    private var openID: String?
    /// A press whose answer was lost goes again as the same press: «bought» twice is one row.
    private var presses = RequestIDs()

    private static func cacheKey(_ id: String) -> String { "boards." + id }

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let found = try await api.boards()
            guard isCurrentLoad(gen) else { return }
            boards = found
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("boards.loadFailed") }
        }
    }

    /// The page from its last copy on the phone, then the server.
    func open(_ id: String, api: APIClient) async {
        if openID != id {
            openID = id
            board = nil
            hasSnapshot = false
            restoreSnapshot(SandyBoard.self, key: Self.cacheKey(id), api: api) { board = $0 }
        }
        await refresh(api: api, quiet: false)
    }

    /// The open page again with its stamp: nothing changes when the server says it is the same.
    func refresh(api: APIClient, quiet: Bool = true) async {
        guard let id = openID else { return }
        let gen = beginLoad()
        defer { endLoad(gen) }
        if !quiet { clearNotice() }
        do {
            let fresh = try await api.board(id: id, stamp: offline ? nil : board?.stamp)
            guard isCurrentLoad(gen), openID == id else { return }
            if let fresh { show(fresh, api: api) }
            markLoaded()
        } catch {
            if quiet && !Self.isConnectionError(error) { return }
            failLoad(error, generation: gen) { notify("boards.loadFailed") }
        }
    }

    private func show(_ fresh: SandyBoard, api: APIClient) {
        guard inItsSession, fresh.id == openID else { return }
        board = fresh
        saveSnapshot(fresh, key: Self.cacheKey(fresh.id), api: api)
        if let i = boards.firstIndex(where: { $0.id == fresh.id }) {
            boards[i].title = fresh.title
            boards[i].icon = fresh.icon
            boards[i].pieces = fresh.pieces.count
        }
    }

    /// A button: what it did is said at once (with its «undo»), or its question asked.
    func press(piece: String, row: String? = nil, api: APIClient) async {
        guard let page = board, !offline, !pressing.contains(piece) else { return }
        pressing.insert(piece)
        defer { pressing.remove(piece) }
        clearNotice()
        let asked = [page.id, piece, row ?? ""].joined(separator: "|")
        do {
            let out = try await api.pressBoard(id: page.id, press: presses.id(for: asked), piece: piece, row: row,
                                               version: page.version)
            presses.answered(asked)
            take(out, api: api)
        } catch let error as APIError where error.code == "changed" {
            presses.answered(asked)
            notice = LanguageManager.shared.s("boards.changed")
            await refresh(api: api, quiet: true)
        } catch let error as APIError {
            presses.failed(asked, error)
            notice = error.message
        } catch {
            notify("boards.pressFailed")
        }
    }

    /// His answer to the question a press asked.
    func answer(_ yes: Bool, api: APIClient) async {
        guard let asked = question, let page = board else { return }
        question = nil
        do {
            take(try await api.answerPress(id: page.id, press: asked.press, yes: yes), api: api)
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("boards.pressFailed")
        }
    }

    private func take(_ out: BoardPress, api: APIClient) {
        guard inItsSession else { return }
        if out.held == true, let press = out.press {
            question = BoardQuestion(press: press, text: out.question ?? "")
            return
        }
        if let fresh = out.board { show(fresh, api: api) }
        if let undo = out.undo {
            ChatStep.offerUndo(undo.asChat, api: api)
        } else if let reply = out.reply, !reply.isEmpty {
            NoticeCenter.shared.post(reply)
        }
        if out.done == true { NotificationCenter.default.post(name: .sandyBoardsChanged, object: nil) }
    }

    /// The screen's change (a name, an order, pieces taken off): a new version, with its «undo».
    func change(_ change: BoardChange, api: APIClient) async {
        guard let page = board else { return }
        clearNotice()
        do {
            let (after, undo) = try await api.changeBoard(id: page.id, change: change)
            show(after, api: api)
            if let undo { ChatStep.offerUndo(undo.asChat, api: api) }
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("boards.saveFailed")
        }
    }

    /// Off the list now, with the server's «undo».
    func delete(_ id: String, api: APIClient) async -> Bool {
        clearNotice()
        do {
            let undo = try await api.deleteBoard(id: id)
            boards.removeAll { $0.id == id }
            if let undo { ChatStep.offerUndo(undo.asChat, api: api) }
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("boards.saveFailed")
        }
        return false
    }

    func restore(to version: Int, api: APIClient) async {
        guard let page = board else { return }
        clearNotice()
        do {
            let (after, undo) = try await api.restoreBoard(id: page.id, version: version)
            show(after, api: api)
            if let undo { ChatStep.offerUndo(undo.asChat, api: api) }
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("boards.saveFailed")
        }
    }

    /// A number as a piece shows it: in the app's digits, a fraction to two places at most,
    /// and its unit after a space that never breaks («٥٠ جنيه»).
    static func number(_ value: Double?, unit: String?) -> String {
        guard let value else { return LanguageManager.shared.s("boards.noValue") }
        let shown = value == value.rounded() && abs(value) < 1e15
            ? AppLocale.number(Int(value)) : AppLocale.number(value)
        let unit = (unit ?? "").trimmingCharacters(in: .whitespaces)
        return unit.isEmpty ? shown : shown + "\u{00A0}" + unit
    }

    /// A chart's place on the x axis as people read it: a day in the app's language.
    static func axisLabel(_ x: String, type: String?) -> String {
        guard type == "date", let day = TablesStore.isoDay.date(from: x) else { return x }
        return AppLocale.dateTime(day, dateStyle: .short, timeStyle: .none)
    }
}
