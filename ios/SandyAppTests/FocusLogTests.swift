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

    func testWeeksGroupFromTheWeeksFirstDayWithTheirTotals() throws {
        var c = calendar
        c.firstWeekday = 1  // Sunday: 13 Dec 2026 starts its week
        let weeks = FocusLog.groups([
            session("2026-12-12T09:00:00Z", 30),
            session("2026-12-13T09:00:00Z", 20),
            session("2026-12-16T09:00:00Z", 25),
        ], by: .week, calendar: c)
        let thisWeek = try XCTUnwrap(c.date(from: DateComponents(year: 2026, month: 12, day: 13)))
        let lastWeek = try XCTUnwrap(c.date(from: DateComponents(year: 2026, month: 12, day: 6)))
        XCTAssertEqual(weeks.map(\.start), [thisWeek, lastWeek])
        XCTAssertEqual(weeks.map(\.minutes), [45, 30])
        XCTAssertEqual(weeks[0].entries.map(\.minutes), [25, 20])
    }

    func testMonthsGroupEveryPageHeHasLoaded() {
        let sessions = (1...40).map { session(String(format: "2026-%02d-10T09:00:00Z", ($0 % 12) + 1), 10) }
        let months = FocusLog.groups(sessions, by: .month, calendar: calendar)
        XCTAssertEqual(months.count, 12)
        XCTAssertEqual(months.first?.start, calendar.date(from: DateComponents(year: 2026, month: 12, day: 1)))
        XCTAssertEqual(months.reduce(0) { $0 + $1.entries.count }, 40)
    }

    @MainActor
    func testGroupNamesSayThisWeekAndThisMonth() throws {
        let lang = LanguageManager.shared
        let now = Date()
        let week = try XCTUnwrap(FocusLog.start(of: now, by: .week, calendar: .current))
        let month = try XCTUnwrap(FocusLog.start(of: now, by: .month, calendar: .current))
        XCTAssertEqual(FocusHistoryText.name(week, .week, lang: lang, now: now), lang.s("focus.history.thisWeek"))
        XCTAssertEqual(FocusHistoryText.name(month, .month, lang: lang, now: now), lang.s("focus.history.thisMonth"))
        let old = try XCTUnwrap(Calendar.current.date(byAdding: .month, value: -3, to: month))
        XCTAssertEqual(FocusHistoryText.name(old, .month, lang: lang, now: now), AppLocale.month(old))
    }
}
