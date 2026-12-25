import XCTest
@testable import SandyApp

/// What the server sends again must not undo what the phone knows: a conversation he deleted, a
/// line that did not go.
@MainActor
final class ChatReloadTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    /// Final audit: the list reloaded while «تراجع» was still offered brought the deleted
    /// conversation back.
    func testAConversationDeletedStaysGoneWhileUndoIsOffered() async {
        defer { UndoCenter.shared.drop() }
        StubNetwork.install(json: #"{"items":[{"id":"c1","title":"أ","updated_at":""},"# +
            #"{"id":"c2","title":"ب","updated_at":""}]}"#)
        let api = TestClient.make()
        let store = ChatStore()
        await store.loadList(api: api)
        XCTAssertEqual(store.conversations.map(\.id), ["c1", "c2"])
        await store.delete(api: api, id: "c1")
        await store.loadList(api: api)
        XCTAssertEqual(store.conversations.map(\.id), ["c2"], "the reload brought back a deleted conversation")
        UndoCenter.shared.undo()
        XCTAssertEqual(store.conversations.map(\.id), ["c1", "c2"])
    }

    /// Final audit: a refresh (a search's result landing) took «أعد المحاولة» off a line that did
    /// not go, and dropped one the server never had. One whose reply is there is not failed.
    func testARefreshKeepsWhatDidNotGo() async {
        var said = [#"{"role":"user","text":"مرحبا","client_msg_id":"m1"}"#,
                    #"{"role":"sandy","text":"أهلين","reply_to":"m1"}"#]
        StubNetwork.install { _ in
            (200, Data(#"{"id":"c5","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c5")
        var refused = ChatMessage(role: "user", text: "ذكّرني", clientMsgId: "m2")
        refused.failed = true
        refused.failedSend = "m2"
        var lost = ChatMessage(role: "user", text: "ما وصلت", clientMsgId: "m3")
        lost.failed = true
        store.messages += [refused, lost]
        said += [#"{"role":"user","text":"ذكّرني","client_msg_id":"m2"}"#, #"{"role":"sandy","text":"خلصت الشغلة"}"#]
        said.append(#"{"role":"sandy","text":"لقيت تلات فنادق"}"#)
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.map(\.text), ["مرحبا", "أهلين", "ذكّرني", "خلصت الشغلة", "لقيت تلات فنادق",
                                                    "ما وصلت"])
        XCTAssertEqual(store.messages.filter(\.failed).map(\.text), ["ذكّرني", "ما وصلت"])
        XCTAssertEqual(store.messages[2].failedSend, "m2")
        said.append(#"{"role":"sandy","text":"تمام","reply_to":"m2"}"#)
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.filter(\.failed).map(\.text), ["ما وصلت"], "its reply is there")
    }
}
