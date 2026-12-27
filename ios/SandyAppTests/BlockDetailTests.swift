import XCTest
@testable import SandyApp

/// The one detail card for an item, a reminder and a log row: its time in words, what it
/// sends back, and where a row came from.
@MainActor
final class BlockDetailTests: XCTestCase {
    private var savedLang: AppLang?
    private let lang = LanguageManager.shared

    override func setUp() async throws {
        savedLang = lang.lang
        lang.setLang(.en)
    }

    override func tearDown() async throws {
        if let savedLang { lang.setLang(savedLang) }
    }

    // MARK: Time in words

    func testTimeAwaySaysHowFar() {
        let now = Date()
        XCTAssertEqual(TimeWords.away(now.addingTimeInterval(23 * 60), now: now),
                       String(format: lang.s("blocks.detail.in"), TaskFormat.span(23, "minute", in: .en)))
        XCTAssertEqual(TimeWords.away(now.addingTimeInterval(-3600), now: now),
                       String(format: lang.s("blocks.detail.ago"), lang.s("blocks.detail.one.hour")))
        XCTAssertEqual(TimeWords.away(now.addingTimeInterval(20), now: now), lang.s("blocks.detail.now"))
        XCTAssertNil(TimeWords.away(now.addingTimeInterval(8 * 86_400), now: now),
                     "past a week the date says enough")
    }

    func testTimeWordsNameTheDay() throws {
        let cal = Calendar.current
        let now = try XCTUnwrap(cal.date(bySettingHour: 10, minute: 0, second: 0, of: Date()))
        let tonight = try XCTUnwrap(cal.date(bySettingHour: 21, minute: 0, second: 0, of: now))
        let tomorrow = try XCTUnwrap(cal.date(byAdding: .day, value: 1, to: tonight))
        XCTAssertTrue(TimeWords.text(tonight, now: now).hasPrefix(lang.s("blocks.detail.today")))
        XCTAssertTrue(TimeWords.text(tomorrow, now: now).hasPrefix(lang.s("blocks.detail.tomorrow")))
        lang.setLang(.ar)
        XCTAssertTrue(TimeWords.text(tonight, now: now).hasPrefix("اليوم"))
        XCTAssertTrue(TimeWords.away(tonight, now: now)?.hasPrefix("بعد") == true)
    }

    // MARK: What it sends back

    func testATaskGoesBackAsItCame() throws {
        let item = ListItem(id: "1", list: "tasks", text: "Call the bank", done: false,
                            due: "2030-05-01T09:00:00Z", priority: "high",
                            data: ["repeat": .string("weekly"), "notes": .string("ask for the form")])
        let out = BlockDraft(.item(item, isHabit: false, hasNotes: true)).itemDraft(isHabit: false, hasNotes: true)
        XCTAssertEqual(out.text, "Call the bank")
        XCTAssertTrue(out.important)
        XCTAssertEqual(out.repeatRule, "weekly")
        XCTAssertEqual(out.notes, "ask for the form")
        XCTAssertEqual(try XCTUnwrap(out.due).timeIntervalSince1970,
                       try XCTUnwrap(NotificationManager.parseISO("2030-05-01T09:00:00Z")).timeIntervalSince1970)
    }

    func testNoTimeTakesTheRepeatWithIt() {
        var draft = BlockDraft(text: "  water the plants ")
        draft.repeatRule = "daily"
        let out = draft.itemDraft(isHabit: false, hasNotes: false)
        XCTAssertEqual(out.text, "water the plants")
        XCTAssertNil(out.due)
        XCTAssertNil(out.repeatRule, "a repeat with no time has nothing to repeat")
        XCTAssertNil(out.notes, "a list with no notes leaves them as they were")
    }

    func testAHabitSendsItsDaysAndClock() {
        let habit = ListItem(id: "2", list: "habits", text: "Read", done: false, due: nil, priority: nil,
                             data: ["days": .array([.number(5), .number(1)]), "time": .string("18:30")])
        let out = BlockDraft(.item(habit, isHabit: true, hasNotes: false)).itemDraft(isHabit: true, hasNotes: false)
        XCTAssertEqual(out.days, [1, 5])
        XCTAssertEqual(out.time, "18:30")
        XCTAssertNil(out.due)
    }

    func testAnExpenseReadsArabicDigits() {
        var draft = BlockDraft(.entry(LogEntry.blank(kind: "expense")))
        draft.amount = "١٢٫٥"
        XCTAssertEqual(draft.expenseAmount, 12.5)
        XCTAssertNil(draft.expenseCategory, "no pick leaves the category to the server")
        draft.kind = "note"
        XCTAssertNil(draft.expenseAmount, "only an expense has an amount")
    }

    func testAReceiptsExpenseShowsWhatWasBought() throws {
        let json = #"""
        {"id":"1","kind":"expense","text":"Zahran Market","data":{
         "amount":293.99,"currency":"EGP","discount":5,"lines_rest":12.5,
         "lines":[{"name":"Tuna","qty":3,"price":59.25},{"name":"Vinegar","qty":1,"price":4.25},{"name":"Bag"},
                  {"name":"Cheese","qty":390,"unit":"g","price":16.36},{"name":"","price":2},{"qty":2}]}}
        """#
        let entry = try JSONDecoder().decode(LogEntry.self, from: Data(json.utf8))
        let receipt = try XCTUnwrap(ReceiptDetails(entry))
        XCTAssertEqual(receipt.lines, [.init(name: "Tuna", quantity: 3, price: 59.25),
                                       .init(name: "Vinegar", quantity: nil, price: 4.25),
                                       .init(name: "Bag", quantity: nil, price: nil),
                                       .init(name: "Cheese", quantity: 390, unit: "g", price: 16.36),
                                       .init(name: "", quantity: nil, price: 2)])
        XCTAssertEqual(receipt.rest, 12.5)
        for unit in ReceiptDetails.units {
            XCTAssertTrue(lang.s("blocks.receipt.unit." + unit).contains("%@"))
        }
        XCTAssertEqual(receipt.discount, 5)
        XCTAssertNil(receipt.tax)
        XCTAssertNil(ReceiptDetails(LogEntry(id: "2", kind: "expense", text: "Lunch", at: nil,
                                             data: ["amount": .number(35)])), "one said in words has none")
    }

    @MainActor
    func testAnExpenseIsNotAddedBeforeHisCurrencyIsKnown() {
        let life = LifeStatsStore.shared
        defer { life.reset() }
        var draft = BlockDraft(.entry(LogEntry.blank(kind: "expense")))
        draft.amount = "20"
        life.reset()
        XCTAssertFalse(draft.needsCurrency, "not read yet: the server says")
        life.noteCurrency("")
        XCTAssertTrue(draft.needsCurrency)
        draft.currency = "USD"
        XCTAssertFalse(draft.needsCurrency)
        life.firstCurrency("USD")
        XCTAssertEqual(life.stats.currency, "USD")
        draft.currency = nil
        XCTAssertEqual(draft.expenseCurrency, "USD")
        life.firstCurrency("ILS")
        XCTAssertEqual(life.stats.currency, "USD", "only the first one he names")
    }

    func testACurrencyChosenByTalkIsAmongTheChoices() {
        XCTAssertEqual(CurrencyRow.choices(with: ""), CurrencyRow.codes)
        XCTAssertEqual(CurrencyRow.choices(with: "ILS"), CurrencyRow.codes)
        XCTAssertEqual(CurrencyRow.choices(with: "MAD").last, "MAD")
        for code in CurrencyRow.codes {
            XCTAssertNotEqual(lang.s("settings.currency." + code), "settings.currency." + code)
        }
    }

    func testAWeeklyReminderIsKeptOnTheDaysPicked() throws {
        XCTAssertEqual(EditTimes.weekdays("FREQ=WEEKLY;BYDAY=MO,WE;INTERVAL=1"), [2, 4])
        XCTAssertEqual(EditTimes.weekdays("FREQ=WEEKLY"), [])
        XCTAssertEqual(EditTimes.weekdays("FREQ=DAILY;BYDAY=MO"), [])
        var draft = BlockDraft(text: "نادي")
        let monday = try XCTUnwrap(Calendar.current.date(from: DateComponents(year: 2026, month: 12, day: 28,
                                                                              hour: 18)))
        draft.time = monday
        draft.repeatRule = "weekly"
        XCTAssertEqual(draft.reminderEdit.recurrence, "weekly")
        XCTAssertEqual(draft.reminderEdit.at, monday)
        XCTAssertNil(draft.firstRing)
        draft.days = [3, 5]
        XCTAssertEqual(draft.firstRing, Calendar.current.date(byAdding: .day, value: 1, to: monday),
                       "the card says the day it rings on")
        XCTAssertEqual(draft.reminderEdit.recurrence, "FREQ=WEEKLY;BYDAY=TU,TH")
        XCTAssertEqual(draft.reminderEdit.at, Calendar.current.date(byAdding: .day, value: 1, to: monday))
    }

    func testAReminderKeepsItsRepeatAndAlarm() {
        let r = ScheduleItem(id: "3", kind: "reminder", text: "Pills", fireAt: "2030-05-01T09:00:00Z",
                             recurrence: "FREQ=DAILY", status: "pending",
                             payload: ["important": .bool(true), "break_focus": .bool(true)])
        let draft = BlockDraft(.reminder(r, allowRepeat: true))
        XCTAssertEqual(draft.repeatRule, "daily")
        XCTAssertTrue(draft.alarm.on)
        XCTAssertTrue(draft.alarm.breaksFocus)
        XCTAssertNotNil(draft.time)
    }

    // MARK: Where it came from

    func testRowsCarryWhereTheyCameIn() throws {
        let json = #"""
        {"id":"1","list":"tasks","text":"x","done":false,"created_at":"2026-12-14T10:00:00Z","source":"voice"}
        """#
        let item = try JSONDecoder().decode(ListItem.self, from: Data(json.utf8))
        XCTAssertEqual(item.source, "voice")
        XCTAssertEqual(item.createdAt, "2026-12-14T10:00:00Z")
        let old = try JSONDecoder().decode(ListItem.self,
                                           from: Data(#"{"id":"1","list":"tasks","text":"x","done":false}"#.utf8))
        XCTAssertNil(old.source, "rows from before say nothing")
        let entry = try JSONDecoder().decode(LogEntry.self,
                                             from: Data(#"{"id":"1","kind":"note","text":"x","source":"chat"}"#.utf8))
        XCTAssertEqual(entry.source, "chat")
    }

    // MARK: Saving the same row more than once

    /// The card saves as he goes and its «تراجع» saves the first version back: each save is
    /// measured against the row as it is now, or putting the old words back sends nothing.
    func testAReminderSavedTwiceCanGoBack() async throws {
        let api = TestClient.make()
        api.token = SessionTests.token("detail-\(UUID().uuidString.prefix(8))")
        defer { Outbox.shared.discard() }
        let first = ScheduleItem(id: "s1", kind: "reminder", text: "Pills",
                                 fireAt: ISO8601DateFormatter().string(from: Date().addingTimeInterval(3600)),
                                 recurrence: "", status: "pending")
        let json = String(bytes: try JSONEncoder().encode([first]), encoding: .utf8) ?? ""
        StubNetwork.install { req in
            req.httpMethod == "GET" ? (200, Data("{\"items\":\(json)}".utf8)) : (200, Data("{}".utf8))
        }
        defer { StubNetwork.uninstall() }
        let store = SchedulesStore()
        await store.load(api: api)
        let at = try XCTUnwrap(NotificationManager.parseISO(first.fireAt))
        let later = at.addingTimeInterval(7200)
        _ = await store.update(api: api, first, SchedulesStore.Edit(text: "Pills at night", at: later,
                                                                    recurrence: nil, alarm: ReminderAlarm()))
        _ = await store.update(api: api, first, SchedulesStore.Edit(text: "Pills", at: at, recurrence: nil,
                                                                    alarm: ReminderAlarm()))
        var patches: [[String: Any]] = []
        for _ in 0..<50 {
            patches = StubNetwork.requests.filter { $0.httpMethod == "PATCH" }.compactMap {
                try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0)) as? [String: Any]
            }
            if patches.count == 2 { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(patches.count, 2)
        XCTAssertEqual(patches.last?["text"] as? String, "Pills", "the old words were not sent back")
        XCTAssertNotNil(patches.last?["fire_at"] ?? patches.last?["at"], "the old time was not sent back")
        XCTAssertEqual(store.items.first?.text, "Pills")
    }
}
