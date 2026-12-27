import XCTest
@testable import SandyApp

/// Audit batch four: the block stores keep what the user just did.
@MainActor
final class BlockStoreTests: XCTestCase {
    private lazy var api = TestClient.make()

    override func setUp() async throws {
        try await super.setUp()
        api.token = SessionTests.token("blocks-\(UUID().uuidString.prefix(8))")
    }

    override func tearDown() async throws {
        UndoCenter.shared.drop()
        Outbox.shared.discard()
        StubNetwork.uninstall()
        try await super.tearDown()
    }

    /// A list's GET answers `rows` after `delay`; writes answer at once.
    private func serve(_ rows: String, delay: TimeInterval = 0) {
        StubNetwork.install { req in
            guard req.httpMethod == "GET" else { return (200, Data("{}".utf8)) }
            // The rows for a list; no log entries (a habit's check-ins are fetched beside it).
            let page = req.url?.path == "/api/items" ? rows : ""
            return (200, Data("{\"items\":[\(page)]}".utf8))
        }
        if delay > 0 { StubNetwork.delay("GET", by: delay) }
    }

    private static let milk = #"{"id":"t1","list":"tasks","text":"حليب","done":false}"#

    /// A done item stays with when it was done (owner, 30 Oct): the done half shows it.
    func testADoneItemKeepsWhenItWasDone() async throws {
        serve(#"{"id":"s1","list":"shopping","text":"رمان","done":true,"done_at":"2026-10-30T09:00:00+00:00"}"#)
        let store = ItemsStore(list: "shopping", done: true)
        await store.load(api: api)
        XCTAssertEqual(store.items.first?.doneAt, "2026-10-30T09:00:00+00:00")
        XCTAssertNotNil(BlockDate.text(store.items.first?.doneAt))
    }

    func testTheLogGoesBackAPageAtATime() async throws {
        StubNetwork.install { req in
            let older = req.url?.query?.contains("until=") == true
            let rows = (0..<(older ? 3 : LogStore.page)).map { n in
                let id = older ? "old\(n)" : "new\(n)"
                return #"{"id":"\#(id)","kind":"note","text":"x","at":"2026-12-0\#(older ? 1 : 9)T09:00:00+00:00"}"#
            }
            return (200, Data("{\"items\":[\(rows.joined(separator: ","))]}".utf8))
        }
        let store = LogStore()
        await store.load(api: api)
        XCTAssertTrue(store.hasOlder)
        await store.loadOlder(api: api)
        XCTAssertEqual(store.entries.count, LogStore.page + 3)
        XCTAssertFalse(store.hasOlder)
    }

    /// «فضّي اللي تمّ»: gone from the done half at once, asked of the server, back if it refused.
    func testClearingTheDoneOnesHidesThemAndPutsThemBackOnARefusal() async throws {
        serve(#"{"id":"s1","list":"shopping","text":"رمان","done":true}"#)
        let store = ItemsStore(list: "shopping", done: true)
        await store.load(api: api)
        StubNetwork.install(json: #"{"ok": true, "hidden": 1}"#)
        await store.hideDone(api: api)
        XCTAssertTrue(store.items.isEmpty)
        XCTAssertEqual(StubNetwork.requests.last?.url?.path, "/api/items/hide-done")
        serve(#"{"id":"s1","list":"shopping","text":"رمان","done":true}"#)
        await store.load(api: api)
        StubNetwork.install(status: 500, json: #"{"error": "x"}"#)
        await store.hideDone(api: api)
        XCTAssertEqual(store.items.map(\.text), ["رمان"], "a refused clear was shown as done")
    }

    /// L2: a change made while a reload was on its way was wiped by the older rows.
    func testAChangeMadeDuringAReloadIsKept() async throws {
        serve("", delay: 0.4)
        let store = ItemsStore(list: "tasks")
        let loading = Task { await store.load(api: api) }
        try await Task.sleep(nanoseconds: 100_000_000)
        await store.add(api: api, text: "خبز")
        await loading.value
        XCTAssertEqual(store.items.map(\.text), ["خبز"], "the reload wiped a row added while it was on its way")
    }

    /// L2: a change in another store does not throw this store's reload away.
    func testAnotherStoresChangeDoesNotDropThisReload() async throws {
        serve(Self.milk, delay: 0.4)
        let store = ItemsStore(list: "tasks")
        let other = ItemsStore(list: "shopping")
        let loading = Task { await store.load(api: api) }
        try await Task.sleep(nanoseconds: 100_000_000)
        await other.add(api: api, text: "خبز")
        await loading.value
        XCTAssertEqual(store.items.map(\.id), ["t1"], "another list's change dropped this one's reload")
    }

    /// L2: a row deleted with «تراجع» still offered came back with the next reload.
    func testARowDeletedWithUndoOfferedStaysGoneOnReload() async throws {
        serve(Self.milk)
        let store = ItemsStore(list: "tasks")
        await store.load(api: api)
        let milk = try XCTUnwrap(store.items.first)
        store.delete(api: api, milk)
        XCTAssertNotNil(UndoCenter.shared.offer)
        await store.load(api: api)
        XCTAssertTrue(store.items.isEmpty, "the reload brought back a row deleted moments ago")
        UndoCenter.shared.undo()
        XCTAssertEqual(store.items.map(\.id), ["t1"], "«تراجع» did not bring it back")
    }

    /// Added from a card's line (owner, 14 Dec): it shows at once, and «تراجع» takes it off
    /// the list and off the server.
    func testAnAddedThingCanBeTakenBack() async throws {
        serve("")
        let store = ItemsStore(list: "shopping")
        await store.load(api: api)
        await store.addWithUndo(api: api, text: "خبز")
        XCTAssertEqual(store.items.map(\.text), ["خبز"])
        let id = try XCTUnwrap(store.items.first?.id)
        XCTAssertNotNil(UndoCenter.shared.offer)
        UndoCenter.shared.undo()
        XCTAssertTrue(store.items.isEmpty, "«تراجع» left the added row on the list")
        for _ in 0..<50 where !StubNetwork.requests.contains(where: { $0.httpMethod == "DELETE" }) {
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertTrue(StubNetwork.requests.contains { $0.httpMethod == "DELETE" && $0.url?.path.hasSuffix(id) == true },
                      "the server was not told to take it off")
    }

    private static let walk = #"{"id":"h1","list":"habits","text":"مشي","done":false}"#

    /// A habits store showing `h1` ticked on `day`, as an app left open overnight holds it.
    private func habitsTicked(on day: String) async throws -> ItemsStore {
        serve(Self.walk)
        let store = ItemsStore(list: "habits")
        await store.load(api: api)
        store.checksDay = day
        store.checkedToday = ["h1": "yesterday-entry"]
        return store
    }

    /// L1: ticked before midnight, the ring was still ticked in the morning, and tapping it
    /// deleted yesterday's check-in and broke the streak.
    func testTappingYesterdaysTickChecksInTodayInstead() async throws {
        let store = try await habitsTicked(on: "2000-01-01")
        let habit = try XCTUnwrap(store.items.first)
        StubNetwork.install(status: 200, json: "{}")
        store.toggle(api: api, habit)
        for _ in 0..<50 where !StubNetwork.requests.contains(where: { $0.httpMethod == "POST" }) {
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertFalse(StubNetwork.requests.contains { $0.httpMethod == "DELETE" },
                       "yesterday's check-in was deleted")
        XCTAssertTrue(StubNetwork.requests.contains { $0.httpMethod == "POST" && $0.url?.path == "/api/entries" },
                      "today was not checked in")
    }

    /// L1: a new day (midnight, or back in front) clears yesterday's ticks.
    func testANewDayClearsYesterdaysTicks() async throws {
        let store = try await habitsTicked(on: "2000-01-01")
        serve("")
        store.startNewDayIfNeeded()
        XCTAssertTrue(store.checkedToday.isEmpty, "yesterday's ticks showed as today's")
        XCTAssertFalse(store.todayComplete)
    }

    /// L1: the ticks are saved with the day they were made, not stamped with today.
    func testTicksAreSavedWithTheirOwnDay() async throws {
        // The write is queued; wait for that queue, not a clock (polling for a second was the
        // old flake on a busy machine).
        let store = try await habitsTicked(on: "2000-01-01")
        let uid = try XCTUnwrap(api.currentUserId)
        struct Checks: Decodable { let day: String }
        await DiskCache.written()
        let saved = DiskCache.load(Checks.self, key: "habits.checks", userId: uid)?.day
        XCTAssertEqual(saved, "2000-01-01", "yesterday's ticks were saved as today's")
        _ = store
    }

    private func waitFor(_ check: () -> Bool) async throws {
        for _ in 0..<50 where !check() { try await Task.sleep(nanoseconds: 20_000_000) }
    }

    private func patches(_ path: String) -> [String] {
        StubNetwork.requests.filter { $0.httpMethod == "PATCH" && $0.url?.path == path }
            .map { String(bytes: StubNetwork.body(of: $0), encoding: .utf8) ?? "" }
    }

    /// L7: ticked done, then back out of the list within four seconds: «تراجع» showed but
    /// the store was gone, so it did nothing and the offer left as if it had worked.
    func testUndoAfterLeavingTheListStillTakesTheTickBack() async throws {
        serve(Self.milk)
        var store: ItemsStore? = ItemsStore(list: "tasks")
        await store?.load(api: api)
        let milk = try XCTUnwrap(store?.items.first)
        store?.toggle(api: api, milk)
        try await waitFor { patches("/api/items/t1").count == 1 }
        store = nil
        UndoCenter.shared.undo()
        try await waitFor { patches("/api/items/t1").count == 2 }
        XCTAssertEqual(patches("/api/items/t1").count, 2, "«تراجع» after leaving the list did nothing")
        XCTAssertTrue(patches("/api/items/t1").last?.contains("\"done\":false") == true)
    }

    private static let oldEntry = #"{"id":"e9","kind":"note","text":"قديم","at":"2025-01-01T10:00:00Z"}"#

    /// L3: an old entry found by search (past the newest rows on the phone) was edited, the
    /// sheet closed as if saved, and nothing was sent.
    func testEditingAnEntryFoundBySearchIsSent() async throws {
        serve("")
        let store = LogStore()
        await store.load(api: api)
        let old = try JSONDecoder().decode(LogEntry.self, from: Data(Self.oldEntry.utf8))
        store.update(api: api, old, text: "جديد", amount: nil,
                     at: try XCTUnwrap(ISO8601DateFormatter().date(from: "2025-01-01T10:00:00Z")))
        try await waitFor { !patches("/api/entries/e9").isEmpty }
        XCTAssertEqual(patches("/api/entries/e9").count, 1, "the edit of an entry found by search was never sent")
    }

    /// L3: the search results kept showing an entry deleted from them, and an edit made there.
    func testSearchResultsFollowAnEditAndADelete() async throws {
        serve("")
        let store = LogStore()
        await store.load(api: api)
        let old = try JSONDecoder().decode(LogEntry.self, from: Data(Self.oldEntry.utf8))
        store.found = [old]
        store.update(api: api, old, text: "جديد", amount: nil,
                     at: try XCTUnwrap(ISO8601DateFormatter().date(from: "2025-01-01T10:00:00Z")))
        XCTAssertEqual(store.found?.first?.text, "جديد", "the search results kept the old words")
        store.delete(api: api, try XCTUnwrap(store.found?.first))
        XCTAssertEqual(store.found?.isEmpty, true, "a deleted entry stayed in the search results")
    }

    private func writes() -> [String] {
        StubNetwork.requests.compactMap { request in
            guard let method = request.httpMethod, method != "GET" else { return nil }
            let body = (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: request))) as? [String: Any]
            return method == "POST" ? "POST " + (body?["text"] as? String ?? "") : method
        }
    }

    /// Final audit: on a slow network a delete went ahead of the add it was for (404, «gone
    /// already»), and the row came back with the next reload.
    func testADeleteNeverReachesTheServerBeforeItsAdd() async throws {
        serve("")
        let store = ItemsStore(list: "shopping")
        await store.load(api: api)
        StubNetwork.delay("POST", by: 0.3)
        await store.add(api: api, text: "خبز")
        await store.addWithUndo(api: api, text: "حليب")
        UndoCenter.shared.undo()
        for _ in 0..<100 where writes().count < 3 { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(writes(), ["POST خبز", "POST حليب", "DELETE"], "«تراجع» went before its add")

        await store.add(api: api, text: "بيض")
        await store.add(api: api, text: "جبنة")
        store.delete(api: api, try XCTUnwrap(store.items.last))
        UndoCenter.shared.commitNow()
        for _ in 0..<100 where writes().count < 6 { try await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(Array(writes().dropFirst(3)), ["POST بيض", "POST جبنة", "DELETE"],
                       "the delete went before its add")
    }

    /// Final audit: a monthly task late by more than a month took its next day from the short
    /// month it passed through (31 January became 28 March; the server says 31 March).
    func testALateMonthlyTaskKeepsItsDayPastAShortMonth() throws {
        let cal = Calendar.current
        func day(_ month: Int, _ day: Int) throws -> Date {
            try XCTUnwrap(cal.date(from: DateComponents(year: 2026, month: month, day: day, hour: 9)))
        }
        let next = ItemsStore.nextDue(try day(1, 31), rule: "monthly", now: try day(3, 10))
        XCTAssertEqual(next, try day(3, 31))
        XCTAssertEqual(ItemsStore.nextDue(try day(1, 31), rule: "monthly", now: try day(2, 1)), try day(2, 28))
        XCTAssertEqual(ItemsStore.nextDue(try day(3, 1), rule: "weekly", now: try day(3, 10)), try day(3, 15))
    }

    /// Final audit: an expense added and then deleted (or refused) still counted in My Life's total.
    func testAnExpenseDeletedOrChangedLeavesMyLifesTotal() async throws {
        serve("")
        LogStore.forgetMade()
        defer { LogStore.forgetMade() }
        func counted() -> Double {
            LogStore.madeSince(.distantPast).reduce(0) { $0 + ($1.amount ?? 0) }
        }
        let store = LogStore(kind: "expense")
        _ = await store.add(api: api, kind: "expense", text: "قهوة", amount: 40)
        XCTAssertEqual(counted(), 40)
        let entry = try XCTUnwrap(store.entries.first)
        store.update(api: api, entry, text: "قهوة", amount: 55, at: Date())
        XCTAssertEqual(counted(), 55, "the total kept the amount before the edit")
        store.delete(api: api, try XCTUnwrap(store.entries.first))
        XCTAssertEqual(counted(), 0, "a deleted expense still counts")
        UndoCenter.shared.undo()
        XCTAssertEqual(counted(), 55, "«تراجع» did not count it again")
        // Its two writes go out in the background: left on their way, they put this account's
        // queue in the next test's place, and that test's reload gave up on it.
        try await waitFor { writes().count == 2 && Outbox.shared.isEmpty }
    }
}
