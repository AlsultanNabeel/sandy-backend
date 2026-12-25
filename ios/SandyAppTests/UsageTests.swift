import XCTest
@testable import SandyApp

/// His month's allowance: his own page in shares, the line under a reply, and the owner's limits.
@MainActor
final class UsageTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private let everyone = """
    {"default_usd": 5.0, "users": [{"user_id": "u1", "label": "Lina", "used_usd": 2.5,
     "limit_usd": 0, "own_limit": true, "state": "unlimited"}]}
    """

    func testHisPageIsRead() async throws {
        StubNetwork.install(json: """
        {"state": "near", "share": 0.83, "renews_on": "2027-01-01",
         "by": [{"kind": "voice", "share": 0.7}, {"kind": "chat", "share": 0.3}]}
        """)
        let store = UsageStore()
        await store.load(api: TestClient.make())
        let usage = try XCTUnwrap(store.usage)
        XCTAssertEqual(usage.state, "near")
        XCTAssertEqual(try XCTUnwrap(usage.share), 0.83, accuracy: 1e-9)
        XCTAssertEqual(usage.by.map(\.kind), ["voice", "chat"])
        let day = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day],
                                                                  from: try XCTUnwrap(usage.renewsDate))
        XCTAssertEqual([day.year, day.month, day.day], [2027, 1, 1])
        XCTAssertEqual(StubNetwork.requests.last?.url?.path, "/api/usage")
    }

    func testNoLimitHasNoShare() async throws {
        StubNetwork.install(json: #"{"state": "unlimited", "share": null, "renews_on": "2027-01-01", "by": []}"#)
        let usage = try await TestClient.make().usage()
        XCTAssertNil(usage.share)
    }

    func testEveryStateAndKindHasItsWords() {
        for table in [L10nUsage.table.ar, L10nUsage.table.en] {
            for state in ["ok", "near", "over", "unlimited"] {
                XCTAssertNotNil(table["\(state).note"], state)
            }
            for kind in ["chat", "voice", "search", "images", "browser", "background"] {
                XCTAssertNotNil(table["kind.\(kind)"], kind)
            }
        }
    }

    func testTheLineUnderAReply() {
        func reply(_ json: String) -> ChatReply {
            let obj = (try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [String: Any] ?? [:]
            return APIClient.doneReply(obj)
        }
        let told = reply(#"{"reply": "هلا", "allowance": {"state": "near", "text": "قرّب يخلص"}}"#)
        XCTAssertEqual(told.allowanceLine, "قرّب يخلص")
        var bubble = ChatMessage(role: "sandy", text: "")
        bubble.take(told)
        XCTAssertEqual(bubble.text, "هلا")
        XCTAssertEqual(bubble.allowanceLine, "قرّب يخلص")
        XCTAssertNil(reply(#"{"reply": "هلا"}"#).allowanceLine)
    }

    func testTheOwnerChangesALimit() async throws {
        StubNetwork.install(json: everyone)
        let store = AllowancesStore()
        await store.setLimit(0, for: "u1", api: TestClient.make())
        XCTAssertEqual(store.allowances?.users.first?.limitUsd, 0)
        XCTAssertEqual(store.allowances?.users.first?.ownLimit, true)
        XCTAssertEqual(StubNetwork.requests.last?.httpMethod, "POST")
        XCTAssertEqual(StubNetwork.requests.last?.url?.path, "/api/owner/allowances")
        XCTAssertFalse(store.saving)
        await store.setLimit(nil, for: "u1", api: TestClient.make())
        let sent = try XCTUnwrap(StubNetwork.requests.last?.httpBody)
        let body = try XCTUnwrap(try JSONSerialization.jsonObject(with: sent) as? [String: Any])
        XCTAssertTrue(body["usd"] is NSNull, "the default again is said, not left out")
    }
}
