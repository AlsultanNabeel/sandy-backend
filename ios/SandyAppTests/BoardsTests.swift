import SwiftUI
import XCTest
@testable import SandyApp

/// Phase four: his pages behind the `boards` switch. The ten pages the server's tests resolve
/// (`tests/fixtures/boards/app/`, the same files) decode and draw in Arabic and English; a piece
/// of a type this app does not know is a small card, never a crash; an unchanged page is a 304
/// that moves nothing; a press brings the page back with it, or asks first.
@MainActor
final class BoardsTests: XCTestCase {
    private var savedLang: AppLang?

    override func setUp() {
        super.setUp()
        savedLang = LanguageManager.shared.lang
    }

    override func tearDown() {
        StubNetwork.uninstall()
        if let savedLang { LanguageManager.shared.setLang(savedLang) }
        super.tearDown()
    }

    // MARK: - The shared pages

    private static let folder = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("tests/fixtures/boards/app", isDirectory: true)

    private func pages() throws -> [(String, SandyBoard)] {
        let files = try FileManager.default.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "json" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
        return try files.map { ($0.lastPathComponent,
                                try JSONDecoder().decode(SandyBoard.self, from: Data(contentsOf: $0))) }
    }

    func testTheTenPagesDecodeWithNoUnknownPiece() throws {
        let all = try pages()
        XCTAssertEqual(all.count, 10)
        for (name, board) in all {
            XCTAssertFalse(board.pieces.isEmpty, name)
            XCTAssertFalse(board.pieces.contains { $0.type == .unknown }, name)
            XCTAssertLessThanOrEqual(board.schema ?? 1, SandyBoard.knownSchema, name)
        }
        let stock = try XCTUnwrap(all.first { $0.0.hasPrefix("01") }?.1)
        XCTAssertEqual(stock.pieces.map(\.type), [.stat, .table, .list, .chart])
        XCTAssertEqual(stock.pieces[1].data?.columns?.first?.name, "الصنف")
        XCTAssertEqual(stock.pieces[3].data?.points?.first?.y, 12)
        let dropped = try XCTUnwrap(all.first { $0.0.hasPrefix("10") }?.1)
        XCTAssertEqual(dropped.pieces[0].error?.code, "piece_gone")
        let buttons = try XCTUnwrap(all.first { $0.0.hasPrefix("08") }?.1)
        XCTAssertEqual(buttons.pieces[0].rowButton?.label, "بعت واحد")
        XCTAssertEqual(buttons.pieces[2].style, "prominent")
    }

    func testAnUnknownPieceDecodesAsUnknown() throws {
        let json = #"{"id": "b", "title": "x", "schema": 1, "version": 1, "pieces": [{"id": "p1", "type": "map", "# +
            #""data": {"zoom": 3}}, {"id": "p2", "type": "heading", "text": "Hi"}], "stamp": "s"}"#
        let board = try JSONDecoder().decode(SandyBoard.self, from: Data(json.utf8))
        XCTAssertEqual(board.pieces.map(\.type), [.unknown, .heading])
    }

    func testEachPageDrawsInArabicAndEnglish() throws {
        let state = AppState()
        for lang in [AppLang.ar, .en] {
            LanguageManager.shared.setLang(lang)
            for (name, board) in try pages() {
                let page = VStack { BoardPieces(board: board) }
                    .frame(width: 390)
                    .environmentObject(LanguageManager.shared)
                    .environmentObject(state)
                    .environment(\.layoutDirection, lang.layoutDirection)
                let renderer = ImageRenderer(content: page)
                renderer.proposedSize = ProposedViewSize(width: 390, height: nil)
                XCTAssertNotNil(renderer.uiImage, "\(name) in \(lang)")
            }
        }
    }

    func testANewerPageAsksForAnUpdate() throws {
        let json = #"{"id": "b", "title": "x", "schema": 9, "pieces": []}"#
        let board = try JSONDecoder().decode(SandyBoard.self, from: Data(json.utf8))
        XCTAssertGreaterThan(board.schema ?? 0, SandyBoard.knownSchema)
    }

    func testTheCardsShowOnlyWithTheSwitch() {
        XCTAssertTrue(BoardsAccess.shows(on: ["boards"]))
        XCTAssertFalse(BoardsAccess.shows(on: ["tables"]))
    }

    func testANumberKeepsItsUnitApart() {
        XCTAssertEqual(BoardsStore.number(50, unit: "جنيه"), AppLocale.number(50) + "\u{00A0}جنيه")
        XCTAssertEqual(BoardsStore.number(nil, unit: "x"), LanguageManager.shared.s("boards.noValue"))
    }

    // MARK: - The store

    private static let page = #"""
    {"board": {"id": "b1", "title": "المخزون", "icon": "cart", "schema": 1, "version": 2, "stamp": "s1",
      "pieces": [{"id": "p1", "type": "button", "label": "زيد", "tool": "list_add", "data": {"enabled": true}}]}}
    """#

    func testAnUnchangedPageIs304AndMovesNothing() async throws {
        let api = TestClient.make()
        var calls = 0
        StubNetwork.install { _ in
            calls += 1
            return calls == 1 ? (200, Data(Self.page.utf8)) : (304, Data())
        }
        let store = BoardsStore()
        await store.open("b1", api: api)
        let first = store.board
        XCTAssertEqual(first?.stamp, "s1")
        await store.refresh(api: api)
        XCTAssertEqual(store.board, first)
        XCTAssertEqual(StubNetwork.requests.last?.value(forHTTPHeaderField: "If-None-Match"), "\"s1\"")
        XCTAssertEqual(StubNetwork.requests.first?.url?.path, "/api/boards/b1")
    }

    func testAPressBringsTheNewPage() async throws {
        let api = TestClient.make()
        StubNetwork.install { req in
            if req.httpMethod == "POST" {
                return (200, Data((#"{"done": true, "reply": "تم", "board": {"id": "b1", "title": "صار", "# +
                    #""version": 2, "stamp": "s2", "pieces": []}}"#).utf8))
            }
            return (200, Data(Self.page.utf8))
        }
        let store = BoardsStore()
        await store.open("b1", api: api)
        await store.press(piece: "p1", api: api)
        XCTAssertEqual(store.board?.title, "صار")
        let sent = try XCTUnwrap(StubNetwork.requests.last)
        XCTAssertEqual(sent.url?.path, "/api/boards/b1/press")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: sent)) as? [String: Any])
        XCTAssertEqual(body["piece"] as? String, "p1")
        XCTAssertEqual(body["version"] as? Int, 2)
        XCTAssertEqual((body["press"] as? String)?.count, 32)
    }

    /// I3-09: a press whose answer was lost, pressed again, ran twice.
    func testAPressWithNoAnswerGoesAgainAsTheSamePress() async throws {
        var status = StubNetwork.offline
        StubNetwork.install { request in
            request.url?.path.hasSuffix("/press") == true ? (status, Data(#"{"done": true, "reply": "تم"}"#.utf8))
                                                          : (200, Data(Self.page.utf8))
        }
        let api = TestClient.make()
        let store = BoardsStore()
        await store.open("b1", api: api)
        for next in [200, 200, 200] {
            await store.press(piece: "p1", api: api)
            status = next
        }
        let ids = StubNetwork.requests.filter { $0.url?.path.hasSuffix("/press") == true }.compactMap {
            (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0)) as? [String: Any])?["press"] as? String
        }
        XCTAssertEqual(ids.count, 3)
        XCTAssertEqual(ids[0], ids[1])
        XCTAssertNotEqual(ids[1], ids[2])
    }

    func testAPressThatAsksWaitsForHisAnswer() async throws {
        let api = TestClient.make()
        let press = String(repeating: "a", count: 32)
        StubNetwork.install { req in
            let path = req.url?.path ?? ""
            if path.hasSuffix("/press") {
                return (200, Data(#"{"held": true, "press": "\#(press)", "question": "أحذف؟"}"#.utf8))
            }
            if path.hasSuffix("/no") || path.hasSuffix("/yes") {
                return (200, Data(#"{"done": false, "reply": "ماشي"}"#.utf8))
            }
            return (200, Data(Self.page.utf8))
        }
        let store = BoardsStore()
        await store.open("b1", api: api)
        await store.press(piece: "p1", api: api)
        XCTAssertEqual(store.question, BoardQuestion(press: press, text: "أحذف؟"))
        await store.answer(false, api: api)
        XCTAssertNil(store.question)
        XCTAssertEqual(StubNetwork.requests.last?.url?.path, "/api/boards/b1/press/\(press)/no")
        await store.press(piece: "p1", api: api)
        await store.answer(true, api: api)
        XCTAssertEqual(StubNetwork.requests.last?.url?.path, "/api/boards/b1/press/\(press)/yes")
    }

    func testAStoreOfAnEndedSessionKeepsNothing() async {
        let api = TestClient.make()
        StubNetwork.install(json: Self.page)
        let store = BoardsStore()
        AccountSession.next()
        await store.open("b1", api: api)
        XCTAssertNil(store.board, "the page of the account that left is not shown")
    }

    func testEveryIdInAPathIsEscaped() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: #"{"versions": []}"#)
        _ = try await api.boardVersions(id: "a/b")
        XCTAssertEqual(StubNetwork.requests.first?.url?.absoluteString.contains("/api/boards/a%2Fb/versions"), true)
    }

    func testALinkOpensOnlyAPlainId() {
        let router = DeepLinkRouter()
        XCTAssertTrue(router.handle(SandyLinks.reminders))
        XCTAssertEqual(router.take(), .reminders, "the widget's reminder opens the reminders")
        XCTAssertTrue(router.handle(SandyLinks.tasksList))
        XCTAssertEqual(router.take(), .tasksList, "the lock screen's tasks open his tasks")
        router.handle(URL(string: "sandy://boards/abc123")!)
        XCTAssertEqual(router.take(), .board("abc123"))
        router.handle(URL(string: "sandy://boards/..%2Fx")!)
        XCTAssertNil(router.take())
    }
}
