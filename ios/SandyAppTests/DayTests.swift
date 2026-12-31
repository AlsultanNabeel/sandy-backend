import XCTest
@testable import SandyApp

/// His day as Today reads it: the next thing, what is late, and the line at the top.
@MainActor
final class DayTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        LanguageManager.shared.setLang(.ar)
        super.tearDown()
    }

    private func moment(_ away: TimeInterval) -> DayMoment {
        let item = ListItem.blank(list: "tasks")
        return DayMoment(date: Date().addingTimeInterval(away), source: .task(item))
    }

    func testTheNextThingSaysHowFarOffItIs() {
        let lang = LanguageManager.shared
        let next = NextUp(moment: moment(2 * 3600 + 30), later: false, lang: lang)
        let caption = next.caption(Date())
        XCTAssertTrue(caption.hasPrefix(lang.s("today.next") + " · "), caption)
        XCTAssertTrue(next.canFinish)
    }

    func testTomorrowsFirstThingSaysTomorrowAndNoDistance() throws {
        let lang = LanguageManager.shared
        let start = Calendar.current.startOfDay(for: Date())
        let nine = try XCTUnwrap(Calendar.current.date(byAdding: DateComponents(day: 1, hour: 9), to: start))
        let next = NextUp(moment: moment(nine.timeIntervalSinceNow), later: true, lang: lang)
        XCTAssertEqual(next.caption(Date()), lang.s("today.nextTomorrow"))
        XCTAssertFalse(next.clock.contains(" · "))
    }

    func testARepeatingReminderHasNoDone() {
        let pills = ScheduleItem(id: "r1", kind: "reminder", text: "الدوا", fireAt: "", recurrence: "FREQ=DAILY",
                                 status: "pending", payload: nil, createdAt: nil, source: nil)
        XCTAssertFalse(DayMoment(date: Date(), source: .reminder(pills)).canFinish)
    }

    /// His tasks as the server has them, and nothing else.
    private func tasks(_ rows: String) {
        StubNetwork.install { request in
            let isTasks = request.url?.path == "/api/items" && (request.url?.query ?? "").contains("list=tasks")
            return (200, Data((isTasks ? #"{"items": [\#(rows)]}"# : #"{"items": []}"#).utf8))
        }
    }

    /// Nothing of the day is lost behind the next thing: a late task and one with no time are both
    /// counted and both on the page of the whole day.
    func testWhatIsLateAndWhatHasNoTimeStayInTheDay() async throws {
        let iso = ISO8601DateFormatter()
        let start = Calendar.current.startOfDay(for: Date())
        let late = iso.string(from: start), next = iso.string(from: start.addingTimeInterval(86_340))
        tasks(#"""
        {"id": "a", "list": "tasks", "text": "a", "done": false, "due": "\#(late)"},
        {"id": "b", "list": "tasks", "text": "b", "done": false, "due": "\#(next)"},
        {"id": "c", "list": "tasks", "text": "c", "done": false}
        """#)
        let day = DayStore()
        await day.tasks.load(api: TestClient.make())
        XCTAssertEqual(day.upNext(.shared)?.moment.id, "tb")
        XCTAssertEqual(day.moments.map(\.id), ["ta", "tb"])
        XCTAssertEqual(day.anytime.map(\.id), ["c"])
        let (title, line) = day.said(.shared)
        XCTAssertEqual(title, LanguageManager.shared.n("today.left", 3))
        XCTAssertTrue(line.contains("b"), "the line names the next thing: \(line)")
    }

    func testTheTopOfTodaySaysOnlyWhatItKnows() async {
        let lang = LanguageManager.shared
        let day = DayStore()
        XCTAssertEqual(day.said(lang).0, lang.s("today.reading"), "an unread day was called clear")
        XCTAssertFalse(day.isClear)

        tasks(#"{"id": "c", "list": "tasks", "text": "c", "done": false}"#)
        await day.tasks.load(api: TestClient.make())
        XCTAssertEqual(day.said(lang).1, lang.s("today.noTimes"))
        XCTAssertFalse(day.isBlank)
    }

    func testTheGreetingFollowsTheHour() {
        XCTAssertEqual(TodayView.greetingKey(hour: 8), TodayView.greetingKey(hour: 5))
        XCTAssertNotEqual(TodayView.greetingKey(hour: 8), TodayView.greetingKey(hour: 14))
        XCTAssertNotEqual(TodayView.greetingKey(hour: 14), TodayView.greetingKey(hour: 21))
        for lang in [AppLang.ar, .en] {
            for hour in [2, 8, 14, 21] {
                let key = TodayView.greetingKey(hour: hour)
                XCTAssertNotEqual(translate(lang, key), key)
            }
        }
    }
}
