import XCTest
@testable import SandyApp

/// An older line of his, edited: what came after it goes and she answers again from there.
@MainActor
final class ChatEditTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        UserDefaults.standard.removeObject(forKey: "sandy_current_conv.")
    }

    private static let talk = #"{"id":"c1","title":"","messages":["#
        + #"{"role":"user","text":"أول","client_msg_id":"m1"},{"role":"sandy","text":"رد أول","reply_to":"m1"},"#
        + #"{"role":"user","text":"تاني","client_msg_id":"m2"},{"role":"sandy","text":"رد تاني","reply_to":"m2"},"#
        + #"{"role":"user","text":"تالت","client_msg_id":"m3"},{"role":"sandy","text":"رد تالت","reply_to":"m3"}]}"#

    private func opened(_ api: APIClient, rewind: Int = 200) async -> ChatStore {
        StubNetwork.install { request in
            let path = request.url?.path ?? ""
            if path == "/api/agent/stream" { return (200, Data("data: {\"reply\":\"تمام\",\"done\":true}\n\n".utf8)) }
            if path.hasSuffix("/rewind") {
                return (rewind, Data((rewind == 200 ? #"{"ok":true}"# : #"{"error":"turn_running"}"#).utf8))
            }
            return (200, Data((path == "/api/conversations/c1" ? Self.talk : #"{"ok":true}"#).utf8))
        }
        let store = ChatStore()
        await store.open(api: api, id: "c1")
        return store
    }

    private func rewinds() -> [[String: Any]] {
        StubNetwork.requests.filter { $0.url?.path.hasSuffix("/rewind") == true }.compactMap {
            try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0)) as? [String: Any]
        }
    }

    func testAnOlderLineTakesWhatCameAfterItWithIt() async throws {
        let api = TestClient.make()
        let store = await opened(api)
        let line = store.messages[2]
        XCTAssertTrue(store.canEdit(line))
        store.editing = line.id
        XCTAssertTrue(store.editingOlder, "he is told what goes")
        _ = await store.edit(api: api, line.id, to: "بدل تاني")
        XCTAssertEqual(store.messages.prefix(4).map(\.text), ["أول", "رد أول", "بدل تاني", "تمام"])
        XCTAssertEqual(store.messages.count, 4)
        let asked = try XCTUnwrap(rewinds().first)
        XCTAssertEqual(asked["client_msg_id"] as? String, "m2")
        XCTAssertEqual(asked["and_after"] as? Bool, true)
    }

    func testTheLastLineAsksForNoMoreThanItsOwnTurn() async throws {
        let api = TestClient.make()
        let store = await opened(api)
        store.editing = store.messages[4].id
        XCTAssertFalse(store.editingOlder)
        _ = await store.edit(api: api, store.messages[4].id, to: "بدل تالت")
        XCTAssertEqual(try XCTUnwrap(rewinds().first)["and_after"] as? Bool, false)
    }

    func testARefusedEditLeavesTheConversationAsItWas() async {
        let api = TestClient.make()
        let store = await opened(api, rewind: 409)
        _ = await store.edit(api: api, store.messages[0].id, to: "غيره")
        XCTAssertEqual(store.messages.map(\.text), ["أول", "رد أول", "تاني", "رد تاني", "تالت", "رد تالت"])
        XCTAssertFalse(store.errorMessage.isEmpty)
    }

    /// The server has no older line that never reached it, so nothing after it could be taken back.
    func testAnOlderLineThatNeverWentIsSentAgainNotEdited() async {
        let store = await opened(TestClient.make())
        store.messages[0].failed = true
        XCTAssertFalse(store.canEdit(store.messages[0]))
        XCTAssertFalse(store.canEdit(store.messages[1]))
    }

    func testOpeningTheSameConversationKeepsTheEditOnItsLine() async {
        let api = TestClient.make()
        let store = await opened(api)
        store.editing = store.messages[2].id
        await store.open(api: api, id: "c1")
        XCTAssertEqual(store.editing, store.messages[2].id)
    }
}
