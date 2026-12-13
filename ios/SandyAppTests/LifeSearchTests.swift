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

    func testDoneItemsAreLeftOut() throws {
        let items: [ListItem] = try decode("""
            [{"id":"i1","list":"shopping","text":"خبز","done":true}]
            """)
        XCTAssertTrue(LifeFound.matching("خبز", items: items, reminders: [], people: [], tables: []).isEmpty)
    }
}
