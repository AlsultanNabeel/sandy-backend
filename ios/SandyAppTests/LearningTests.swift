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
        // Gone at once with «تراجع» (no question); the server hears of it only when the offer ends.
        StubNetwork.install(status: 204, json: "")
        store.remove(store.rules[0], api: api)
        XCTAssertTrue(store.rules.isEmpty)
        XCTAssertFalse(paths().contains("DELETE /api/rules/r1"), "the delete went before the undo offer ended")
        UndoCenter.shared.undo()
        XCTAssertEqual(store.rules.map(\.id), ["r1"], "undo did not bring the rule back")
        store.remove(store.rules[0], api: api)
        UndoCenter.shared.commitNow()
        for _ in 0..<40 where !paths().contains("DELETE /api/rules/r1") {
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertTrue(store.rules.isEmpty)
        XCTAssertTrue(paths().contains("DELETE /api/rules/r1"))
        XCTAssertEqual(paths().filter { $0 == "DELETE /api/rules/r1" }.count, 1)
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
        StubNetwork.install(json: #"{"ok": true, "id": "s1", "made": {"kind": "task_create", "id": "t1"}, "# +
            #""reply": "تمام"}"#)
        await store.accept(id: "s1", api: api)
        XCTAssertEqual(store.accepted.map(\.id), ["s1"])
        XCTAssertEqual(store.done, "تمام")
        StubNetwork.install(json: #"{"status": "dropped"}"#)
        await store.refuse(id: "s1", never: true, api: api)
        XCTAssertTrue(paths().contains("POST /api/suggestions/s1/refuse"))
    }

    /// His weekly summary: read with the suggestions, set and turned off from the screen; a
    /// refusal keeps what he had and says the server's words.
    func testTheWeeklySummaryIsReadSetAndTurnedOff() async throws {
        let api = TestClient.make()
        let store = SuggestionsStore()
        StubNetwork.install(json: """
        {"suggestions": [], "today": {"offered": 0, "max": 2},
         "weekly": {"on": true, "weekday": 6, "at": "18:00"}}
        """)
        await store.load(api: api)
        XCTAssertEqual(store.weekly, WeeklySummary(on: true, weekday: 6, at: "18:00"))
        StubNetwork.install(json: #"{"weekly": {"on": true, "weekday": 1, "at": "09:30"}}"#)
        await store.setWeekly(WeeklySummary(on: true, weekday: 1, at: "09:30"), api: api)
        XCTAssertEqual(store.weekly, WeeklySummary(on: true, weekday: 1, at: "09:30"))
        let sent = try XCTUnwrap(StubNetwork.requests.last)
        XCTAssertEqual("\(sent.httpMethod ?? "") \(sent.url?.path ?? "")", "PUT /api/suggestions/weekly")
        let body = try JSONSerialization.jsonObject(with: StubNetwork.body(of: sent)) as? [String: Any]
        XCTAssertEqual(body?["weekday"] as? Int, 1)
        XCTAssertEqual(body?["at"] as? String, "09:30")
        XCTAssertEqual(body?["on"] as? Bool, true)
        StubNetwork.install(status: 400, json: #"{"error": "bad_time", "message": "Pick a time"}"#)
        await store.setWeekly(WeeklySummary(on: true, weekday: 1, at: "x"), api: api)
        XCTAssertEqual(store.weekly.at, "09:30")
        XCTAssertEqual(store.notice, "Pick a time")
        StubNetwork.install(json: #"{"weekly": {"on": false, "weekday": null, "at": null}}"#)
        await store.setWeekly(WeeklySummary(on: false, weekday: nil, at: nil), api: api)
        XCTAssertFalse(store.weekly.on)
    }

    /// A wheel changes at every step: one request, with where he stopped.
    func testFiveQuickStepsAreOneRequestWithTheLast() async throws {
        let store = SuggestionsStore()
        let api = TestClient.make()
        StubNetwork.install(json: #"{"weekly": {"on": true, "weekday": 6, "at": "18:05"}}"#)
        await withTaskGroup(of: Void.self) { group in
            for minute in 1...5 {
                group.addTask { @MainActor in
                    await store.setWeekly(WeeklySummary(on: true, weekday: 6, at: "18:0\(minute)"), api: api,
                                          after: .milliseconds(150))
                }
                try? await Task.sleep(nanoseconds: 10_000_000)
                XCTAssertEqual(store.weekly.at, "18:0\(minute)", "the wheel jumped back")
            }
        }
        XCTAssertEqual(StubNetwork.requests.count, 1)
        let sent = StubNetwork.body(of: StubNetwork.requests[0])
        let body = try JSONSerialization.jsonObject(with: sent) as? [String: Any]
        XCTAssertEqual(body?["at"] as? String, "18:05")
    }

    /// A server without the weekly summary reads as off.
    func testAPageWithoutTheWeeklySummaryReadsAsOff() async {
        let store = SuggestionsStore()
        StubNetwork.install(json: #"{"suggestions": [], "today": {"offered": 0, "max": 2}}"#)
        await store.load(api: TestClient.make())
        XCTAssertFalse(store.weekly.on)
    }

    /// The weekly summary's push opens the Suggestions screen, where its suggestions wait.
    func testTheWeeklySummarysPushOpensTheSuggestions() {
        XCTAssertEqual(NotificationManager.route(kind: "weekly_summary", identifier: "x"), .suggestions)
    }

    /// `sandy://suggestions` opens the Suggestions screen.
    func testTheLinkOpensTheSuggestionsScreen() {
        let router = DeepLinkRouter.shared
        XCTAssertTrue(router.handle(URL(string: "sandy://suggestions") ?? URL(fileURLWithPath: "/")))
        XCTAssertEqual(router.take(), .suggestions)
    }

    /// Final audit: with no internet a quiet refresh closed the skill he was reading.
    func testARefreshThatCannotReadTheSkillLeavesItOpen() async {
        let skill = #"{"id":"k1","name":"أ","description":"","status":"active","version":1,"successes":0,"# +
            #""last_used_at":"","tools":[],"blocked":0"#
        let whole = skill + #","when_to_use":"","pitfalls":[],"check":"","steps":[],"versions":[]}"#
        var status = 200
        StubNetwork.install { request in
            request.url?.path == "/api/skills" ? (200, Data(#"{"skills":[\#(skill)}],"auto":false}"#.utf8))
                : (status, Data(whole.utf8))
        }
        let api = TestClient.make()
        let store = SkillsStore()
        await store.open("k1", api: api)
        XCTAssertNotNil(store.opened)
        status = 500
        await store.refresh(api: api)
        XCTAssertNotNil(store.opened, "one failed read closed the open skill")
        status = 404
        await store.refresh(api: api)
        XCTAssertNil(store.opened, "a skill that is gone stayed open")
    }

    /// Final audit: the server's code was looked for in the words shown, so a scene's name taken
    /// already read as «could not save».
    func testATakenSceneNameIsSaidAsSuch() async {
        StubNetwork.install(status: 409, json: #"{"ok":false,"error":"exists"}"#)
        let store = RobotStore()
        let added = await store.add(api: TestClient.make(), name: "n", label: "ليل", icon: "moon", actions: [])
        XCTAssertFalse(added)
        XCTAssertEqual(store.notice, LanguageManager.shared.s("robot.nameExists"))
    }
}
