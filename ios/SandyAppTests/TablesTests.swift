import XCTest
@testable import SandyApp

/// Phase three: his tables behind the `tables` switch: the list read, a table's rows a page at
/// a time, every id in a path escaped, and a value shown in the app's digits.
@MainActor
final class TablesTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func paths() -> [String] {
        StubNetwork.requests.map { "\($0.httpMethod ?? "") \($0.url?.path ?? "")" }
    }

    func testTheCardsShowOnlyWithTheSwitch() {
        XCTAssertTrue(TablesAccess.shows(on: ["tables"]))
        XCTAssertFalse(TablesAccess.shows(on: ["tasks"]))
    }

    func testTheTablesAreRead() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: """
        {"tables": [{"id": "t1", "name": "المخزون", "key_field": "f1", "rows": 2, "rev": 3,
          "version": 1, "updated_at": "2026-12-06T10:00:00+00:00",
          "fields": [{"id": "f1", "name": "الصنف", "type": "text"},
                     {"id": "f2", "name": "الكمية", "type": "number", "unit": "كيلو"}]}]}
        """)
        let rows = try await api.tables()
        XCTAssertEqual(rows.map(\.name), ["المخزون"])
        XCTAssertEqual(rows[0].keyField, "f1")
        XCTAssertEqual(rows[0].fields[1].unit, "كيلو")
        XCTAssertEqual(paths(), ["GET /api/tables"])
    }

    func testARowsPageCarriesItsCursor() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: """
        {"rows": [{"id": "r1", "text": "رز", "values": {"f1": "رز", "f2": 3}}], "count": 2, "next": "1"}
        """)
        let page = try await api.tableRows(id: "a/b", cursor: "1")
        XCTAssertEqual(page.rows[0].values["f2"]?.number, 3)
        XCTAssertEqual(page.next, "1")
        XCTAssertEqual(StubNetwork.requests.first?.url?.absoluteString.contains("/api/tables/a%2Fb/rows"), true)
    }

    func testAValueIsShownAsTheCellShowsIt() {
        XCTAssertEqual(TablesStore.plain(.string("رز")), "رز")
        XCTAssertEqual(TablesStore.plain(.null), "")
        XCTAssertFalse(TablesStore.plain(.number(12)).isEmpty)
    }

    private let expenses = SandyTable(
        id: "t2", name: "المصاريف",
        fields: [TableField(id: "note", name: "ملاحظة", type: "text"),
                 TableField(id: "cat", name: "الفئة", type: "choice", options: ["صحة", "أكل"]),
                 TableField(id: "amount", name: "المبلغ", type: "number", unit: "جنيه"),
                 TableField(id: "day", name: "اليوم", type: "date"),
                 TableField(id: "stars", name: "تقييم", type: "rating", max: 5)],
        keyField: "note", rows: 3, rev: 1, version: 1)

    /// 8 Dec: «50جنيه» on the card. A number and its unit have a space between them that never
    /// breaks the line; a number with no unit stays bare; a date shows in the app's language.
    func testANumberAndItsUnitAreApart() {
        let amount = expenses.fields[2]
        let shown = TablesStore.shown(.number(50), field: amount)
        XCTAssertEqual(shown, TablesStore.plain(.number(50)) + "\u{00A0}جنيه")
        XCTAssertEqual(TablesStore.shown(.number(50), field: TableField(id: "n", name: "n", type: "number")),
                       TablesStore.plain(.number(50)))
        let day = TablesStore.shown(.string("2026-12-08"), field: expenses.fields[3])
        XCTAssertNotEqual(day, "2026-12-08", "a day is shown as a date, not as the server keeps it")
        XCTAssertEqual(TablesStore.shown(.string("soon"), field: expenses.fields[3]), "soon")
        XCTAssertEqual(TablesStore.shown(.number(3), field: expenses.fields[4]), "★★★")
        XCTAssertEqual(TablesStore.shown(.null, field: amount), "")
    }

    /// 8 Dec: a row with no note showed «—». Its title falls back to the next filled field
    /// (the category here), named so the card does not show it twice; «—» only when none is.
    func testARowWithNoNameTakesTheNextFilledField() {
        let named = TableRow(id: "r1", text: "صيدلية", values: ["note": .string("صيدلية"), "cat": .string("صحة")])
        XCTAssertEqual(TablesStore.title(named, in: expenses).text, "صيدلية")
        XCTAssertEqual(TablesStore.title(named, in: expenses).field, "note")
        let bare = TableRow(id: "r2", text: " ", values: ["cat": .string("صحة"), "amount": .number(75)])
        XCTAssertEqual(TablesStore.title(bare, in: expenses).text, "صحة")
        XCTAssertEqual(TablesStore.title(bare, in: expenses).field, "cat")
        let amountOnly = TableRow(id: "r3", text: "", values: ["cat": .string(""), "amount": .number(75)])
        XCTAssertTrue(TablesStore.title(amountOnly, in: expenses).text.hasSuffix("جنيه"))
        let empty = TableRow(id: "r4", text: "", values: [:])
        XCTAssertEqual(TablesStore.title(empty, in: expenses).text, "—")
        XCTAssertNil(TablesStore.title(empty, in: expenses).field)
    }

    /// 9 Dec: the card's title falls back to the category before the date, whatever the order
    /// of the fields.
    func testACardTitleTakesTheCategoryBeforeTheDate() {
        let dayFirst = SandyTable(
            id: "t3", name: "المصاريف",
            fields: [TableField(id: "day", name: "اليوم", type: "date"),
                     TableField(id: "note", name: "ملاحظة", type: "text"),
                     TableField(id: "cat", name: "الفئة", type: "choice", options: ["صحة"])],
            keyField: "note", rows: 1, rev: 1, version: 1)
        let row = TableRow(id: "r", text: "", values: ["day": .string("2026-12-09"), "cat": .string("صحة")])
        XCTAssertEqual(TablesStore.title(row, in: dayFirst).field, "cat")
    }

    private func page(_ from: Int, _ to: Int, next: String?) -> Data {
        let rows = (from..<to).map { #"{"id":"r\#($0)","text":"صف \#($0)","values":{}}"# }.joined(separator: ",")
        let tail = next.map { #","next":"\#($0)""# } ?? ""
        return Data(#"{"rows":[\#(rows)],"count":250\#(tail)}"#.utf8)
    }

    /// I2-18: a second table that did not load showed the first one's rows.
    func testAnotherTableNeverShowsTheRowsOfTheOneBefore() async {
        let store = TablesStore()
        let api = TestClient.make()
        StubNetwork.install { [page] _ in (200, page(0, 3, nil)) }
        await store.open("a", api: api)
        XCTAssertEqual(store.rows.count, 3)
        StubNetwork.install(status: 500, json: "{}")
        await store.open("b", api: api)
        XCTAssertEqual(store.rows.count, 0)
    }

    /// I2-19: a page that failed ended the list, and a search saw only the first hundred.
    func testAFailedPageIsOfferedAgainAndASearchReadsThemAll() async {
        let store = TablesStore()
        let api = TestClient.make()
        var broken = true
        StubNetwork.install { [page] req in
            let at = req.url?.query?.components(separatedBy: "cursor=").dropFirst().first ?? "0"
            switch at {
            case "0": return (200, page(0, 100, "100"))
            case "100": return broken ? (400, Data("{}".utf8)) : (200, page(100, 200, "200"))
            default: return (200, page(200, 250, nil))
            }
        }
        await store.open("a", api: api)
        await store.more(api: api)
        XCTAssertTrue(store.moreFailed)
        XCTAssertTrue(store.hasMore, "the list ended at a page that failed")
        broken = false
        await store.more(api: api)
        XCTAssertFalse(store.moreFailed)
        XCTAssertEqual(store.rows.count, 200)
        await store.all(api: api)
        XCTAssertEqual(store.rows.count, 250)
        XCTAssertFalse(store.hasMore)
    }

    /// I2-20, I2-21: a new row's day is the one shown, and an edit sends only what he changed.
    func testARowSendsTheDayShownAndOnlyWhatChanged() {
        let today = TablesStore.isoDay.string(from: Date())
        var new = RowDraft(table: expenses, row: nil)
        XCTAssertEqual(new.changes(), ["day": .string(today)])
        new.days["day"] = nil
        XCTAssertEqual(new.changes(), [:])
        let row = TableRow(id: "r", text: "x", values: ["note": .string("x"), "amount": .number(50),
                                                        "day": .string("2026-12-01")])
        var draft = RowDraft(table: expenses, row: row)
        XCTAssertEqual(draft.changes(), [:])
        draft.texts["note"] = "y"
        XCTAssertEqual(draft.changes(), ["note": .string("y")])
        draft.days["day"] = nil
        XCTAssertEqual(draft.changes()["day"], .null)
    }

    /// 9 Dec: the grid's fixed column is the row's number unless the server pinned a field the
    /// table has.
    func testTheFixedColumnIsTheRowNumberUnlessAFieldIsPinned() throws {
        XCTAssertNil(TablesStore.pinned(in: expenses))
        var pinned = expenses
        pinned.pinned = "day"
        XCTAssertEqual(TablesStore.pinned(in: pinned)?.id, "day")
        pinned.pinned = "gone"
        XCTAssertNil(TablesStore.pinned(in: pinned))
        pinned.pinned = ""
        XCTAssertNil(TablesStore.pinned(in: pinned))
        let data = Data((#"{"id": "t", "name": "n", "fields": [], "key_field": "f1", "pinned": "f1", "rows": 0, "# +
            #""rev": 1, "version": 1}"#).utf8)
        XCTAssertEqual(try JSONDecoder().decode(SandyTable.self, from: data).pinned, "f1")
    }

    /// A column's header sorts by it: numbers by value (not as text: 9 before 75), dates by the
    /// day, text as people read it; the other way on a second tap; a row with no value last
    /// either way.
    func testAColumnSortsByItsType() {
        let rows = [
            TableRow(id: "a", text: "",
                     values: ["amount": .number(75), "day": .string("2026-12-01"), "note": .string("ب")]),
            TableRow(id: "b", text: "",
                     values: ["amount": .number(9), "day": .string("2026-11-30"), "note": .string("أ")]),
            TableRow(id: "c", text: "", values: ["day": .string("2026-12-08"), "note": .string("ت")]),
        ]
        let amount = expenses.fields[2], day = expenses.fields[3], note = expenses.fields[0]
        XCTAssertEqual(TablesStore.sorted(rows, by: amount, down: false).map(\.id), ["b", "a", "c"])
        XCTAssertEqual(TablesStore.sorted(rows, by: amount, down: true).map(\.id), ["a", "b", "c"])
        XCTAssertEqual(TablesStore.sorted(rows, by: day, down: false).map(\.id), ["b", "a", "c"])
        XCTAssertEqual(TablesStore.sorted(rows, by: day, down: true).map(\.id), ["c", "a", "b"])
        XCTAssertEqual(TablesStore.sorted(rows, by: note, down: false).map(\.id), ["b", "a", "c"])
    }

    private func signedIn() -> APIClient {
        let api = TestClient.make()
        api.token = SessionTests.token("tables-\(UUID().uuidString.prefix(8))")
        return api
    }

    /// Final audit: a refused change put the whole list back as it was before it, so a row
    /// added meanwhile went from the screen.
    func testARefusedChangePutsBackOnlyItsRow() async {
        defer { Outbox.shared.discard() }
        let api = signedIn()
        let store = TablesStore()
        StubNetwork.install { request in
            request.httpMethod == "PATCH" ? (400, Data(#"{"error":"bad","message":"لأ"}"#.utf8))
                : (200, Data(#"{"rows":[{"id":"r1","text":"رز","values":{"f1":"رز"}}],"count":1}"#.utf8))
        }
        await store.open("t1", api: api)
        StubNetwork.delay("PATCH", by: 0.3)
        let row = store.rows[0]
        let refused = Task { await store.save(table: "t1", row: row, values: ["f1": .string("برغل")], api: api) }
        try? await Task.sleep(for: .milliseconds(100))
        await store.save(table: "t1", row: nil, values: ["f1": .string("سكر")], api: api)
        await refused.value
        XCTAssertEqual(store.rows.map { $0.values["f1"] }, [.string("رز"), .string("سكر")])
        XCTAssertEqual(store.notice, "لأ")
    }

    /// Final audit: a row added while the table was being read was wiped by the older answer.
    func testARowAddedWhileTheTableIsReadStays() async {
        defer { Outbox.shared.discard() }
        let api = signedIn()
        let store = TablesStore()
        var made = false
        StubNetwork.install { request in
            if request.httpMethod == "POST" { made = true; return (200, Data("{}".utf8)) }
            let more = made ? #",{"id":"r2","text":"سكر","values":{}}"# : ""
            return (200, Data(#"{"rows":[{"id":"r1","text":"رز","values":{}}\#(more)],"count":1,"next":"n"}"#.utf8))
        }
        await store.open("t1", api: api)
        StubNetwork.delay("GET", by: 0.4)
        StubURLProtocol.pauses = [:]
        let reading = Task { await store.open("t1", api: api) }
        try? await Task.sleep(for: .milliseconds(100))
        await store.save(table: "t1", row: nil, values: [:], api: api)
        await reading.value
        XCTAssertEqual(store.rows.count, 2, "the older answer wiped the row just added")
        XCTAssertTrue(store.hasMore)
    }

    // MARK: - The deleted ones

    private func deletedStore(_ api: APIClient) async -> DeletedPagesStore {
        StubNetwork.install { request in
            let body = request.url?.path == "/api/tables/deleted"
                ? #"{"tables": [{"id": "t1", "name": "المخزون", "rows": 12, "#
                    + #""deleted_at": "2026-12-26T10:00:00+00:00", "until": "2027-01-02T10:00:00+00:00"}]}"#
                : #"{"boards": [{"id": "b1", "title": "المحل", "icon": "cart", "pieces": 3, "version": 1, "#
                    + #""deleted_at": "2026-12-27T10:00:00+00:00", "until": "2027-01-03T10:00:00+00:00"}]}"#
            return (200, Data(body.utf8))
        }
        let store = DeletedPagesStore()
        await store.load(tables: true, boards: true, api: api)
        return store
    }

    func testTheDeletedTablesAndPagesAreTogetherNewestFirst() async throws {
        let store = await deletedStore(TestClient.make())
        XCTAssertEqual(store.pages.map(\.name), ["المحل", "المخزون"])
        let table = try XCTUnwrap(store.pages.last)
        let end = try XCTUnwrap(NotificationManager.parseISO(table.until))
        XCTAssertEqual(table.daysLeft(now: end.addingTimeInterval(-86_400 * 2 - 60)), 3)
        XCTAssertEqual(table.daysLeft(now: end.addingTimeInterval(-60)), 1)
    }

    func testBringingOneBackTakesItOffTheList() async throws {
        let api = TestClient.make()
        let store = await deletedStore(api)
        StubNetwork.install(json: #"{"table": {}}"#)
        let back = await store.bringBack(try XCTUnwrap(store.pages.last), api: api)
        XCTAssertTrue(back)
        XCTAssertEqual(paths(), ["POST /api/tables/t1/undelete"])
        XCTAssertEqual(store.pages.map(\.id), ["b1"])
    }

    func testOneWhoseNameWasTakenStaysAndSaysWhy() async throws {
        let api = TestClient.make()
        let store = await deletedStore(api)
        StubNetwork.install(status: 409, json: #"{"error": "name_taken", "message": "عندك صفحة تانية بهالاسم"}"#)
        let back = await store.bringBack(try XCTUnwrap(store.pages.first), api: api)
        XCTAssertFalse(back)
        XCTAssertEqual(store.pages.count, 2)
        XCTAssertEqual(store.notice, "عندك صفحة تانية بهالاسم")
    }
}
