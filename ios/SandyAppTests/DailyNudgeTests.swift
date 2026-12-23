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
}
