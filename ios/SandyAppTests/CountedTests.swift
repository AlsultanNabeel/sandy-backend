import XCTest
@testable import SandyApp

/// A count and its noun, as each language counts: «مهمتين», never «٢ مهام».
@MainActor
final class CountedTests: XCTestCase {
    func testArabicPicksTheNounsForm() {
        let say = { (n: Int) in counted(.ar, "blocks.habitStreak", n) }
        XCTAssertEqual(say(1), "سلسلة يوم")
        XCTAssertEqual(say(2), "سلسلة يومين")
        for n in [0, 3, 5, 10, 103] { XCTAssertTrue(say(n).hasSuffix(" أيام"), say(n)) }
        for n in [11, 25, 99, 100, 101, 111] { XCTAssertTrue(say(n).hasSuffix(" يوم"), say(n)) }
    }

    func testEnglishPicksOneOrMany() {
        XCTAssertTrue(counted(.en, "tables.rows", 1).hasSuffix(" row"))
        for n in [0, 2, 11] { XCTAssertTrue(counted(.en, "tables.rows", n).hasSuffix(" rows")) }
    }

    /// Every text with forms has all of them: four in Arabic, two in English.
    func testEveryCountHasItsForms() {
        for key in ["blocks.habitStreak", "blocks.habitCommitted", "blocks.notif.morning.tasks",
                    "blocks.notif.morning.reminders", "blocks.notif.morning.habits", "boards.pieces",
                    "boards.ratings", "control.ir.buttonsCount", "developer.turns", "developer.lastDays",
                    "focus.history.count", "hub.timeLeft", "idle.lockedIn", "radio.fails", "skills.successes",
                    "skills.blocked", "tables.rows", "tasks.failures", "today.brief.tasks", "today.brief.habits"] {
            XCTAssertEqual(translate(.ar, key).components(separatedBy: "|").count, 4, key)
            XCTAssertLessThanOrEqual(translate(.en, key).components(separatedBy: "|").count, 2, key)
            for n in [1, 2, 7, 20] {
                XCTAssertFalse(counted(.ar, key, n).contains("|"), key)
                XCTAssertFalse(counted(.en, key, n).contains("|"), key)
            }
        }
    }
}
