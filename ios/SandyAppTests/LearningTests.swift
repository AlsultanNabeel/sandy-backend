import XCTest
@testable import SandyApp

/// Phase five: the Rules screen behind `rules` and the Suggestions screen behind `routines`:
/// his rules read, added, paused and removed, and what Sandy offers, answered from the screen.
@MainActor
final class LearningTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func paths() -> [String] {
        StubNetwork.requests.map { "\($0.httpMethod ?? "") \($0.url?.path ?? "")" }
    }

    private let ruleJSON = """
    {"id": "r1", "text": "بلا إيموجي", "lang": "ar", "status": "active",
     "created_at": "2026-12-06T09:00:00.123456+00:00", "updated_at": "2026-12-06T09:00:00+00:00"}
    """

    func testEachScreenShowsOnlyWithItsSwitch() {
        XCTAssertTrue(RulesAccess.shows(on: ["rules"]))
        XCTAssertFalse(RulesAccess.shows(on: ["routines"]))
        XCTAssertTrue(SuggestionsAccess.shows(on: ["routines"]))
        XCTAssertFalse(SuggestionsAccess.shows(on: ["rules"]))
    }

    func testTheRulesAreRead() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: #"{"rules": [\#(ruleJSON)], "max": 20}"#)
        let page = try await api.learnedRules()
        XCTAssertEqual(page.rules.map(\.text), ["بلا إيموجي"])
        XCTAssertEqual(page.max, 20)
        XCTAssertFalse(page.rules[0].paused)
        XCTAssertNotNil(page.rules[0].date)
        XCTAssertEqual(paths(), ["GET /api/rules"])
    }

    func testTheStoreAddsPausesAndRemovesARule() async {
        let api = TestClient.make()
        let store = RulesStore()
        StubNetwork.install(json: #"{"rule": \#(ruleJSON)}"#)
        let kept = await store.add("  بلا إيموجي ", api: api)
        XCTAssertTrue(kept)
        XCTAssertEqual(store.rules.map(\.id), ["r1"])
        StubNetwork.install(json: #"{"rule": \#(ruleJSON.replacingOccurrences(of: "active", with: "paused"))}"#)
        await store.setPaused(true, id: "r1", api: api)
        XCTAssertTrue(store.rules[0].paused)
        StubNetwork.install(status: 500, json: #"{"error": "x"}"#)
        await store.setPaused(false, id: "r1", api: api)
        XCTAssertTrue(store.rules[0].paused, "a resume that failed was shown as done")
        StubNetwork.install(status: 204, json: "")
        await store.remove(id: "r1", api: api)
        XCTAssertTrue(store.rules.isEmpty)
        XCTAssertTrue(paths().contains("DELETE /api/rules/r1"))
    }

    func testARefusalIsTheServersOwnWords() async {
        let api = TestClient.make()
        let store = RulesStore()
        StubNetwork.install(status: 409, json: #"{"error": "full", "message": "I already keep 20 rules"}"#)
        let kept = await store.add("one more", api: api)
        XCTAssertFalse(kept)
        XCTAssertEqual(store.notice, "I already keep 20 rules")
    }

    func testSuggestionsAreReadAndAnswered() async throws {
        let api = TestClient.make()
        let store = SuggestionsStore()
        StubNetwork.install(json: """
        {"suggestions": [{"id": "s1", "text": "بدك أشوفلك الطقس كل يوم؟", "cadence": "daily",
          "weekday": null, "at": "07:45", "status": "new", "seen": 3},
         {"id": "s2", "text": "x", "cadence": "weekly", "weekday": 5, "at": "18:00",
          "status": "dropped", "seen": 3}],
         "today": {"offered": 1, "max": 2}}
        """)
        await store.load(api: api)
        XCTAssertEqual(store.open.map(\.id), ["s1"])
        XCTAssertEqual(store.unwanted.map(\.id), ["s2"])
        XCTAssertEqual(store.today, SuggestionsToday(offered: 1, max: 2))
        StubNetwork.install(json: #"{"ok": true, "id": "s1", "made": {"kind": "task_create", "id": "t1"}, "reply": "تمام"}"#)
        await store.accept(id: "s1", api: api)
        XCTAssertEqual(store.accepted.map(\.id), ["s1"])
        XCTAssertEqual(store.done, "تمام")
        StubNetwork.install(json: #"{"status": "dropped"}"#)
        await store.refuse(id: "s1", never: true, api: api)
        XCTAssertTrue(paths().contains("POST /api/suggestions/s1/refuse"))
    }

    /// `sandy://suggestions` opens the Suggestions screen.
    func testTheLinkOpensTheSuggestionsScreen() {
        let router = DeepLinkRouter.shared
        XCTAssertTrue(router.handle(URL(string: "sandy://suggestions")!))
        XCTAssertEqual(router.take(), .suggestions)
    }
}
