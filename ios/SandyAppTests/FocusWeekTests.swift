import XCTest
@testable import SandyApp

/// The week at the top of the focus stats: only the sessions the server sent, only this week's.
final class FocusWeekTests: XCTestCase {
    private var calendar: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        c.firstWeekday = 1   // Sunday
        return c
    }

    private func session(_ at: String, _ minutes: Int, done: Bool) -> FocusSession {
        FocusSession(label: "", minutes: minutes, completed: done, startedAt: at)
    }

    func testOnlyThisWeeksSessionsCountEachOnItsDay() throws {
        let now = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-16T12:00:00Z"))   // a Wednesday
        let week = FocusWeek.make([
            session("2026-12-13T09:00:00+00:00", 25, done: true),        // Sunday, the week's first day
            session("2026-12-16T10:30:00.123+00:00", 15, done: false),   // today, stopped early
            session("2026-12-12T23:00:00+00:00", 40, done: true),        // last week
            session("2026-12-20T00:00:00Z", 30, done: true),             // next week
            session("", 60, done: true),                                 // no start: counts nowhere
        ], now: now, calendar: calendar)

        XCTAssertEqual(week.minutes, 40)
        XCTAssertEqual(week.done, 1)
        XCTAssertEqual(week.days.map(\.minutes), [25, 0, 0, 15, 0, 0, 0])
        XCTAssertEqual(calendar.component(.weekday, from: week.days[0].start), 1)
    }

    func testNoSessionThisWeekIsZeroNotMadeUp() throws {
        let now = try XCTUnwrap(ISO8601DateFormatter().date(from: "2026-12-16T12:00:00Z"))
        let week = FocusWeek.make([session("2026-11-01T09:00:00Z", 25, done: true)], now: now, calendar: calendar)
        XCTAssertEqual(week.minutes, 0)
        XCTAssertEqual(week.done, 0)
        XCTAssertEqual(week.days.count, 7)
    }
}
