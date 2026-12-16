import XCTest
@testable import SandyApp

/// The list of past sessions on Focus: by day, newest first, none under a minute or without a start.
final class FocusLogTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = .gmt
        return c
    }

    private func session(_ at: String, _ minutes: Int, _ label: String = "", done: Bool = true) -> FocusSession {
        FocusSession(label: label, minutes: minutes, completed: done, startedAt: at)
    }

    func testSessionsGroupByDayNewestFirstWithTheDaysTotal() {
        let days = FocusLog.days([
            session("2026-12-15T08:00:00Z", 25, "reading"),
            session("2026-12-16T10:30:00.123+00:00", 15, "code", done: false),
            session("2026-12-16T14:00:00+00:00", 50, "code"),
        ], calendar: calendar)

        XCTAssertEqual(days.count, 2)
        XCTAssertEqual(days[0].minutes, 65)
        XCTAssertEqual(days[0].entries.map(\.minutes), [50, 15])
        XCTAssertEqual(days[0].entries.last?.completed, false)
        XCTAssertEqual(days[1].entries.map(\.label), ["reading"])
    }

    func testUnderAMinuteOrNoStartNeverShows() {
        let days = FocusLog.days([
            session("2026-12-16T09:00:00Z", 0),
            session("", 40),
        ], calendar: calendar)
        XCTAssertTrue(days.isEmpty)
    }

    func testOnlyTheNewestDaysShow() {
        let sessions = (1...9).map { session(String(format: "2026-12-%02dT09:00:00Z", $0), 10) }
        let days = FocusLog.days(sessions, calendar: calendar, limit: 7)
        XCTAssertEqual(days.count, 7)
        XCTAssertEqual(days.first?.day, calendar.date(from: DateComponents(year: 2026, month: 12, day: 9)))
    }
}
