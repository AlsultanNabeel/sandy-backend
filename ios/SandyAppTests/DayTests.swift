import XCTest
@testable import SandyApp

/// Today's one large thing and what stays behind it.
@MainActor
final class DayTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        LanguageManager.shared.setLang(.ar)
        super.tearDown()
    }

    private func moment(_ away: TimeInterval) -> DayMoment {
        let item = ListItem.blank(list: "tasks")
        return DayMoment(id: "t1", date: Date().addingTimeInterval(away), text: "البنك", source: .task(item))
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
        XCTAssertFalse(DayMoment(id: "r1", date: Date(), text: "الدوا", source: .reminder(pills)).canFinish)
    }

    /// Nothing of the day is lost behind the one large thing: a late task and one with no time are
    /// both counted and both on the rest-of-day page.
    func testWhatIsNotTheNextThingIsTheRestOfTheDay() async throws {
        let iso = ISO8601DateFormatter()
        let start = Calendar.current.startOfDay(for: Date())
        let late = iso.string(from: start), next = iso.string(from: start.addingTimeInterval(86_340))
        StubNetwork.install { request in
            let isTasks = request.url?.path == "/api/items" && (request.url?.query ?? "").contains("list=tasks")
            return (200, Data((isTasks ? #"""
            {"items": [{"id": "a", "list": "tasks", "text": "a", "done": false, "due": "\#(late)"},
                       {"id": "b", "list": "tasks", "text": "b", "done": false, "due": "\#(next)"},
                       {"id": "c", "list": "tasks", "text": "c", "done": false}]}
            """# : #"{"items": []}"#).utf8))
        }
        let day = DayStore()
        await day.tasks.load(api: TestClient.make())
        XCTAssertEqual(day.upNext(.shared)?.moment.id, "tb")
        XCTAssertEqual(day.restOfDay.map(\.id), ["ta"])
        XCTAssertEqual(day.anytime.map(\.id), ["c"])
        XCTAssertEqual(day.more(besides: true, hub: false), 2)
    }

    func testOnlyAShortAnswerIsLarge() {
        func reply(_ text: String) -> ChatMessage { ChatMessage(role: "sandy", text: text) }
        XCTAssertTrue(reply("الساعة 4 عندك بنك.").isShort)
        XCTAssertFalse(reply(String(repeating: "كلام ", count: 40)).isShort)
        XCTAssertFalse(reply("1\n2\n3\n4").isShort)
    }
}
