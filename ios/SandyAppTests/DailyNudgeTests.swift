import XCTest
@testable import SandyApp

/// Audit batch four: the daily card tries again after a failure and says when an answer
/// did not go.
@MainActor
final class DailyNudgeTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func client() -> APIClient {
        let api = TestClient.make()
        api.token = SessionTests.token("nudge-\(UUID().uuidString.prefix(8))")
        return api
    }

    /// L11: the first fetch failed (no network at launch) and the card never came that day.
    func testAFailedFetchIsTriedAgain() async {
        let api = client()
        let store = DailyNudgeStore()
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        await store.loadIfNeeded(api: api)
        XCTAssertNil(store.nudge)
        StubNetwork.install(status: 200, json: #"{"kind":"agenda","text":"يومك خفيف"}"#)
        await store.loadIfNeeded(api: api)
        XCTAssertEqual(store.nudge?.text, "يومك خفيف", "a failed first fetch kept the card away all day")
    }

    /// I3-27: an app kept alive showed yesterday's line until it was killed.
    func testANewDayAsksForItsLine() async {
        let api = client()
        let store = DailyNudgeStore()
        StubNetwork.install(json: #"{"kind":"agenda","text":"مبارح"}"#)
        await store.loadIfNeeded(api: api)
        StubNetwork.install(json: #"{"kind":"agenda","text":"اليوم"}"#)
        await store.loadIfNeeded(api: api)
        XCTAssertEqual(store.nudge?.text, "مبارح", "once a day")
        store.now = { Date().addingTimeInterval(86_400) }
        await store.loadIfNeeded(api: api)
        XCTAssertEqual(store.nudge?.text, "اليوم")
    }

    /// I2-15, I3-02: only a real return, and not twice within a moment.
    func testAReturnReadsAgain() {
        let start = Date()
        var gate = ReturnGate(now: start)
        XCTAssertFalse(gate.back(now: start.addingTimeInterval(600)), "it never left")
        gate.left()
        XCTAssertFalse(gate.back(now: start.addingTimeInterval(5)))
        gate.left()
        XCTAssertTrue(gate.back(now: start.addingTimeInterval(3600)))
        gate.left()
        XCTAssertFalse(gate.back(now: start.addingTimeInterval(3605)))
    }

    /// L11: an answer that did not go stopped the spinner and said nothing.
    func testAFailedAnswerIsShownAndKept() async {
        let store = DailyNudgeStore()
        store.nudge = DailyNudge(kind: .question, qid: "q1", text: "شو بتحب تقرا؟")
        store.answer = "روايات"
        StubNetwork.install(status: 500, json: "{}")
        await store.submit(api: client())
        XCTAssertTrue(store.sendFailed, "a failed answer said nothing")
        XCTAssertFalse(store.answered)
        XCTAssertEqual(store.answer, "روايات")
        StubNetwork.install(status: 200, json: "{}")
        await store.submit(api: client())
        XCTAssertFalse(store.sendFailed)
        XCTAssertTrue(store.answered)
    }

    private let question = #"{"kind":"question","qid":"hobby","text":"شو هوايتك؟"}"#

    func testSkippingGoesToTheServerAndHidesItToday() async throws {
        let api = client()
        let store = DailyNudgeStore()
        StubNetwork.install(json: question)
        await store.loadIfNeeded(api: api)
        XCTAssertTrue(store.isVisible)
        StubNetwork.install(json: #"{"ok": true}"#)
        let skipped = await store.skip(api: api)
        XCTAssertTrue(skipped)
        XCTAssertFalse(store.isVisible)
        XCTAssertEqual(StubNetwork.requests.first?.url?.path, "/api/daily-nudge/skip")
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(
            with: StubNetwork.body(of: StubNetwork.requests[0])) as? [String: String])
        XCTAssertEqual(sent, ["qid": "hobby"])
    }

    func testASkipThatDidNotGoShowsItAgain() async {
        let api = client()
        let store = DailyNudgeStore()
        StubNetwork.install(json: question)
        await store.loadIfNeeded(api: api)
        StubNetwork.install(status: 500, json: "{}")
        let skipped = await store.skip(api: api)
        XCTAssertFalse(skipped)
        XCTAssertTrue(store.isVisible)
    }

    /// Skipped on his other phone: this one hears of it when he comes back to Today.
    func testAQuestionSettledElsewhereLeavesButNotUnderHisWriting() async {
        let api = client()
        let store = DailyNudgeStore()
        StubNetwork.install(json: question)
        await store.loadIfNeeded(api: api)
        StubNetwork.install(json: #"{"kind":"none"}"#)
        store.answer = "السباحة"
        await store.loadIfNeeded(api: api)
        XCTAssertTrue(store.isVisible, "it went while he was writing")
        store.answer = ""
        await store.loadIfNeeded(api: api)
        XCTAssertFalse(store.isVisible)
    }

    func testStoppingHerQuestionsHidesThemAndTellsTheServer() async throws {
        let api = client()
        let store = DailyNudgeStore()
        defer { NotificationPrefs.clear() }
        StubNetwork.install(json: question)
        await store.loadIfNeeded(api: api)
        StubNetwork.install(json: "{}")
        await store.stopQuestions(api: api)
        XCTAssertFalse(store.isVisible)
        let post = try XCTUnwrap(StubNetwork.requests.first { $0.url?.path == "/api/notification-settings" })
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: post)) as? [String: Any])
        XCTAssertEqual(sent["question"] as? Bool, false)
    }

    /// Settings kept by the app before this switch, or sent by a server without it, still read.
    func testSettingsFromBeforeTheSwitchAreKept() throws {
        let old = #"{"reminders":false,"daily":true,"proactive":true,"quiet_start":"22:00","quiet_end":"07:00"}"#
        let prefs = try JSONDecoder().decode(NotificationPrefs.self, from: Data(old.utf8))
        XCTAssertFalse(prefs.reminders)
        XCTAssertEqual(prefs.quietStart, "22:00")
        XCTAssertTrue(prefs.question)
    }
}
