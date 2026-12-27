import XCTest
@testable import SandyApp

/// Audit batch four: the outbox keeps what the server could not take yet, and drops only
/// what the server refused for good.
@MainActor
final class OutboxTests: XCTestCase {
    private lazy var api = TestClient.make()

    override func setUp() async throws {
        try await super.setUp()
        api.token = SessionTests.token("outbox-\(UUID().uuidString.prefix(8))")
    }

    override func tearDown() async throws {
        Outbox.shared.discard()
        Outbox.shared.now = Date.init
        StubNetwork.uninstall()
        try await super.tearDown()
    }

    private func answer(_ status: Int) {
        StubNetwork.install(status: status, json: "{}")
    }

    private func writes(_ method: String = "POST") -> Int {
        StubNetwork.requests.filter { $0.httpMethod == method }.count
    }

    /// Sends one write; true when its caller was told it was refused.
    private func send(_ method: String = "POST", _ path: String = "/api/items") async -> Bool {
        do {
            try await Outbox.shared.send(api, path, method: method,
                                         body: method == "DELETE" ? nil : ["text": "حليب"])
            return false
        } catch {
            return true
        }
    }

    /// Siri says what waits on the phone waits, not that it was added.
    func testAnAddWithNoInternetIsNotSaidToHaveArrived() async throws {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        _ = await send()
        XCTAssertFalse(Outbox.shared.isEmpty)
        XCTAssertFalse(["أ", "a"].contains(IntentAPI.addedText("أ", "a")))
        Outbox.shared.discard()
        XCTAssertTrue(["أ", "a"].contains(IntentAPI.addedText("أ", "a")))
    }

    /// K2: a deploy or a restart answers 503 for a moment; the change was dropped for good.
    func testAServerErrorKeepsTheChange() async {
        answer(503)
        let refused = await send()
        XCTAssertFalse(refused, "a passing server error undid the change")
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a 503")
    }

    /// K2: a request that timed out on the server's side is tried again, not dropped.
    func testATimeoutKeepsTheChange() async {
        answer(408)
        let refused = await send()
        XCTAssertFalse(refused)
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a 408")
    }

    /// K2: too many requests means later, not never.
    func testTooManyRequestsKeepsTheChange() async {
        answer(429)
        let refused = await send()
        XCTAssertFalse(refused)
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a 429")
    }

    /// K2: the session ended; the change stays for its own account.
    func testAnEndedSessionKeepsTheChange() async {
        answer(401)
        _ = await send()
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a 401")
    }

    /// An app too old for the server: the change waits for the updated app, not dropped.
    func testAnAppToUpdateKeepsTheChange() async {
        StubNetwork.install(status: 426, json: #"{"error":"update_app"}"#)
        _ = await send()
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a 426")
    }

    /// His yes to the AI services is still to come: the change waits for it, not dropped.
    func testAConsentToComeKeepsTheChange() async {
        StubNetwork.install(status: 403, json: #"{"error":"consent_needed"}"#)
        _ = await send()
        XCTAssertEqual(Outbox.shared.count, 1, "the change left the queue on a consent_needed")
    }

    /// K2: a 429 waits as long as the server asked before anything is sent again.
    func testTooManyRequestsWaitsWhatTheServerAsked() async throws {
        answer(429)
        StubURLProtocol.headers = ["Retry-After": "120"]
        _ = await send()
        let wait = try XCTUnwrap(Outbox.shared.notBefore).timeIntervalSinceNow
        XCTAssertGreaterThan(wait, 110, "the server's wait was not kept")
        answer(200)
        await Outbox.shared.drain(api)
        XCTAssertEqual(writes(), 0, "sent again before the server's wait was over")
        XCTAssertEqual(Outbox.shared.count, 1)
    }

    /// K2: the pause ends and the kept change goes out by itself.
    func testAKeptChangeGoesOutWhenThePauseEnds() async throws {
        answer(503)
        _ = await send()
        XCTAssertNotNil(Outbox.shared.notBefore)
        answer(200)
        Outbox.shared.stopWaiting()
        await Outbox.shared.drain(api)
        XCTAssertEqual(writes(), 1)
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// K2: a change the server keeps answering «not now» does not hold the queue for ever:
    /// it is parked with a notice, and the rest goes on.
    func testAChangeThatKeepsFailingIsParkedNotLost() async throws {
        StubNetwork.install { req in (req.url?.path == "/api/items/stuck" ? 503 : 200, Data("{}".utf8)) }
        _ = await send("PATCH", "/api/items/stuck")
        for _ in 1..<Outbox.maxTries {
            Outbox.shared.stopWaiting()
            await Outbox.shared.drain(api)
        }
        XCTAssertEqual(Outbox.shared.parkedCount, 1, "a change that kept failing was dropped or still blocks")
        XCTAssertTrue(Outbox.shared.isEmpty)
        XCTAssertTrue(Outbox.shared.hasUnsent, "a sign-out would lose it without a warning")
        XCTAssertEqual(NoticeCenter.shared.notice?.text, LanguageManager.shared.s("blocks.outboxParked"))
        _ = await send()
        XCTAssertEqual(writes(), 1, "the change behind it was held up")
    }

    /// K2: or after a day of «not now», however few tries that was.
    func testAChangeFailingForADayIsParked() async throws {
        answer(503)
        _ = await send()
        Outbox.shared.now = { Date().addingTimeInterval(Outbox.maxAge + 60) }
        Outbox.shared.stopWaiting()
        await Outbox.shared.drain(api)
        XCTAssertEqual(Outbox.shared.parkedCount, 1)
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// K2: back in front, a parked change is tried again and goes out once the server is back.
    func testAParkedChangeIsTriedAgainBackInFront() async throws {
        answer(503)
        _ = await send()
        Outbox.shared.now = { Date().addingTimeInterval(Outbox.maxAge + 60) }
        Outbox.shared.stopWaiting()
        await Outbox.shared.drain(api)
        XCTAssertEqual(Outbox.shared.parkedCount, 1)
        Outbox.shared.now = Date.init
        answer(200)
        await Outbox.shared.retryParked(api)
        XCTAssertEqual(writes(), 1)
        XCTAssertFalse(Outbox.shared.hasUnsent)
    }

    /// A change the server refuses for good is dropped and its caller told, so it is undone.
    func testARefusedChangeIsDroppedAndItsCallerTold() async {
        answer(400)
        let refused = await send()
        XCTAssertTrue(refused)
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// L9: a row Sandy already deleted from chat: «not found» on a delete is what was asked.
    func testDeletingWhatIsAlreadyGoneIsDone() async {
        answer(404)
        let refused = await send("DELETE", "/api/items/abc")
        XCTAssertFalse(refused, "deleting a row already gone brought it back with an error")
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// A 404 on anything but a delete is still a refusal.
    func testNotFoundOnAnEditIsARefusal() async {
        answer(404)
        let refused = await send("PATCH", "/api/items/abc")
        XCTAssertTrue(refused)
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// A «done» whose answer was lost goes again with the same id, so a repeating task moves once;
    /// the next tap has its own.
    func testATickSentAgainIsTheSameTick() async throws {
        func ticks() throws -> [String] {
            try StubNetwork.requests.compactMap { r in
                let body = try JSONSerialization.jsonObject(with: r.httpBody ?? Data()) as? [String: Any]
                return body?["tick"] as? String
            }
        }
        answer(503)
        try await api.updateItem(id: "abc", done: true)
        Outbox.shared.now = { Date().addingTimeInterval(3600) }
        await Outbox.shared.drain(api)
        try await api.updateItem(id: "abc", done: true)
        let sent = try ticks()
        XCTAssertGreaterThanOrEqual(sent.count, 2)
        XCTAssertEqual(sent.first?.count, 32)
        XCTAssertEqual(Set(sent.prefix(2)).count, 1, "the same tap went with two ids")
        answer(200)
        Outbox.shared.now = { Date().addingTimeInterval(90_000) }
        await Outbox.shared.drain(api)
        XCTAssertEqual(Set(try ticks()).count, 2, "two taps are two ticks")
    }

    /// L8: a change queued offline and refused later had no one waiting on it: the refusal
    /// was kept where nothing read it (growing for ever), with no notice and no reload.
    func testARefusalNobodyWaitsOnIsShownAndNotKept() async {
        answer(StubNetwork.offline)
        _ = await send()
        XCTAssertEqual(Outbox.shared.count, 1)
        NoticeCenter.shared.drop()
        let reloaded = expectation(forNotification: .sandyBlocksChanged, object: nil)
        answer(400)
        await Outbox.shared.drain(api)
        XCTAssertTrue(Outbox.shared.isEmpty)
        XCTAssertEqual(Outbox.shared.refusedCount, 0, "a refusal nobody reads was kept")
        XCTAssertEqual(NoticeCenter.shared.notice?.text, LanguageManager.shared.s("blocks.outboxRefused"))
        await fulfillment(of: [reloaded], timeout: 1)
    }

    /// I3-23: «start over» threw the unsent changes away even when it then failed.
    func testNothingIsSentDuringAResetAndAFailedOneKeepsTheChange() async {
        answer(503)
        _ = await send()
        XCTAssertEqual(Outbox.shared.count, 1)
        Outbox.shared.stopWaiting()
        answer(200)
        struct Refused: Error {}
        do {
            try await Outbox.shared.paused {
                await Outbox.shared.drain(self.api)
                XCTAssertEqual(self.writes(), 0, "sent while the reset ran")
                throw Refused()
            }
            XCTFail("the reset's failure was swallowed")
        } catch {}
        XCTAssertEqual(Outbox.shared.count, 1)
        await Outbox.shared.drain(api)
        XCTAssertEqual(writes(), 1)
    }

    /// Two waited on a pass that was ending: the first to wake found it still there and left,
    /// so its write stayed unsent and a screen reloading beside it showed «no connection».
    func testAWriteMadeWhileAPassEndsIsSent() async throws {
        answer(200)
        StubNetwork.delay("PUT", by: 0.3)
        let first = Task { await self.send("PUT") }
        for _ in 0..<100 where writes("PUT") == 0 { try await Task.sleep(nanoseconds: 10_000_000) }
        // The queue it came from is gone, so the pass ends without sending what comes next.
        Outbox.shared.discard()
        let reload = Task { await Outbox.shared.drain(self.api) }
        let second = Task { await self.send() }
        await reload.value
        _ = await (first.value, second.value)
        XCTAssertEqual(writes(), 1, "the write waited with nothing to send it")
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// A queue is sent with its own account's sign-in, and waits for it after a switch.
    func testAWaitingWriteStaysWithItsAccount() async throws {
        answer(200)
        StubNetwork.delay("POST", by: 0.3)
        let mine = api.token
        let first = Task { await self.send() }
        for _ in 0..<100 where writes() == 0 { try await Task.sleep(nanoseconds: 10_000_000) }
        let second = Task { await self.send("PUT") }
        for _ in 0..<100 where Outbox.shared.count < 2 { try await Task.sleep(nanoseconds: 10_000_000) }
        api.token = SessionTests.token("next-\(UUID().uuidString.prefix(8))")
        _ = await (first.value, second.value)
        XCTAssertEqual(writes("PUT"), 0, "it did not stay with its account")
        api.token = mine
        await Outbox.shared.drain(api)
        XCTAssertEqual(writes("PUT"), 1, "it did not wait for its own account")
        XCTAssertTrue(Outbox.shared.isEmpty)
    }
}
