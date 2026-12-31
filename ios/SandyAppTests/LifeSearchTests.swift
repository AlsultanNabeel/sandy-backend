import XCTest
@testable import SandyApp

/// The search on My Life looks in everything he keeps, not only the log: list items,
/// reminders, people and tables. Arabic is matched as he'd type it: «احمد» finds «أحمد»,
/// «مدرسه» finds «مدرسة».
final class LifeSearchTests: XCTestCase {
    private func decode<T: Decodable>(_ json: String) throws -> T {
        try JSONDecoder().decode(T.self, from: Data(json.utf8))
    }

    func testEveryKindIsSearched() throws {
        let items: [ListItem] = try decode("""
            [{"id":"i1","list":"shopping","text":"لوز لأحمد","done":false},
             {"id":"i2","list":"shopping","text":"خبز","done":false}]
            """)
        let reminders: [ScheduleItem] = try decode("""
            [{"id":"r1","kind":"reminder","text":"اتصل بأحمد","fire_at":"2026-12-13T16:30:00Z"},
             {"id":"r2","kind":"reminder","text":"الدوا","fire_at":"2026-12-13T18:00:00Z"}]
            """)
        let people: [Person] = try decode("""
            [{"id":"p1","name":"أحمد","relation":"صاحب","work":"","notes":[],"mentions":3},
             {"id":"p2","name":"سارة","relation":"أخت","work":"","notes":["بتحب أحمد"],"mentions":1}]
            """)
        let found = LifeFound.matching("احمد", items: items, reminders: reminders, people: people, tables: [])
        XCTAssertEqual(found.items.map(\.id), ["i1"])
        XCTAssertEqual(found.reminders.map(\.id), ["r1"])
        XCTAssertEqual(found.people.map(\.id), ["p1", "p2"], "a note counts too")
        XCTAssertFalse(found.isEmpty)
    }

    func testArabicSpellingsMatch() {
        XCTAssertTrue(LifeFound.matches("مدرسة إبراهيم", "مدرسه ابراهيم"))
        XCTAssertTrue(LifeFound.matches("مستشفى", "مستشفي"))
        XCTAssertTrue(LifeFound.matches("Shopping list", "shop"))
        XCTAssertFalse(LifeFound.matches("خبز", "لوز"))
    }

    /// I2-17: the second letter cancelled the first one's requests, and the empty answers were
    /// kept as what he has; the same after one search with no network.
    @MainActor
    func testTheNextLetterStillFindsHisThings() async {
        defer { StubNetwork.uninstall() }
        StubNetwork.install { req in
            let path = req.url?.path ?? ""
            if path.hasSuffix("/api/schedules") {
                return (200, Data((#"{"items":[{"id":"r1","kind":"reminder","text":"موعد الدكتور","# +
                    #""fire_at":"2026-12-30T10:00:00Z"}]}"#).utf8))
            }
            if path.hasSuffix("/api/people") { return (404, Data("{}".utf8)) }
            return (200, Data(#"{"items":[],"tables":[],"lists":[]}"#.utf8))
        }
        StubNetwork.delay("GET", by: 0.4)
        let store = LifeSearchStore()
        let api = TestClient.make()
        let first = Task { await store.search(api: api, "م", lists: ["shopping"]) }
        try? await Task.sleep(for: .milliseconds(100))
        first.cancel()
        await store.search(api: api, "مو", lists: ["shopping"])
        XCTAssertEqual(store.found.reminders.map(\.id), ["r1"])
        // The log alone is asked for each word, on the server.
        func asked() -> Int { StubNetwork.requests.filter { !($0.url?.query ?? "").contains("q=") }.count }
        let before = asked()
        await store.search(api: api, "موعد", lists: ["shopping"])
        XCTAssertEqual(asked(), before, "a whole answer is asked for once")
    }

    @MainActor
    func testASearchWithNoNetworkIsNotKeptAsEmpty() async {
        defer { StubNetwork.uninstall() }
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        let store = LifeSearchStore()
        let api = TestClient.make()
        await store.search(api: api, "موعد", lists: [])
        StubNetwork.install(json: #"{"items":[{"id":"r1","kind":"reminder","text":"موعد","# +
            #""fire_at":"2026-12-30T10:00:00Z"}],"people":[],"max":9,"tables":[],"lists":[]}"#)
        await store.search(api: api, "موعد", lists: [])
        XCTAssertEqual(store.found.reminders.map(\.id), ["r1"])
    }

    func testDoneItemsAreLeftOut() throws {
        let items: [ListItem] = try decode("""
            [{"id":"i1","list":"shopping","text":"خبز","done":true}]
            """)
        XCTAssertTrue(LifeFound.matching("خبز", items: items, reminders: [], people: [], tables: []).isEmpty)
    }
}
