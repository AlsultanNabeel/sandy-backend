import XCTest
@testable import SandyApp

/// The month My Life adds the phone's new entries to is the server's (Gregorian) month,
/// whatever calendar the phone shows: under a Hijri calendar an expense from the start of
/// this Gregorian month was left out of «this month's spending».
final class LifeStatsMonthTests: XCTestCase {
    func testThisMonthIsTheGregorianMonthOnAHijriPhone() throws {
        var hijri = Calendar(identifier: .islamicUmmAlQura)
        hijri.timeZone = try XCTUnwrap(TimeZone(identifier: "Asia/Riyadh"))
        var greg = Calendar(identifier: .gregorian)
        greg.timeZone = hijri.timeZone
        // 25 Oct 2026; 2 Oct 2026 is in the same Gregorian month and the previous Hijri one.
        let now = try XCTUnwrap(greg.date(from: DateComponents(year: 2026, month: 10, day: 25, hour: 12)))
        let early = try XCTUnwrap(greg.date(from: DateComponents(year: 2026, month: 10, day: 2, hour: 12)))
        XCTAssertNotEqual(hijri.component(.month, from: now), hijri.component(.month, from: early),
                          "the dates must straddle a Hijri month for this test to mean anything")

        let iso = ISO8601DateFormatter()
        let entry = try JSONDecoder().decode(LogEntry.self, from: Data("""
            {"id":"e1","kind":"expense","text":"قهوة","at":"\(iso.string(from: early))","data":{"amount":5}}
            """.utf8))
        let stats = LifeStats(spent: 0)
        let out = stats.including([entry], now: now, calendar: hijri)
        XCTAssertEqual(out.spent, 5)
    }

    func testOnlyWhatIsInHisCurrencyIsAdded() {
        func spent(_ data: [String: JSONValue]) -> LogEntry {
            LogEntry(id: UUID().uuidString, kind: "expense", text: "x",
                     at: ISO8601DateFormatter().string(from: Date()), data: data)
        }
        let waiting = spent(["paid": .number(20), "paid_currency": .string("USD")])
        let rows = [spent(["amount": .number(5), "currency": .string("ILS")]), spent(["amount": .number(7)]),
                    spent(["amount": .number(20), "currency": .string("USD")]), waiting]
        XCTAssertEqual(LifeStats(spent: 0, currency: "ILS").including(rows).spent, 12)
        XCTAssertEqual(LifeStats(spent: 0, currency: "").including(rows).spent, 32, "none chosen: as before")
        XCTAssertEqual(waiting.paid?.amount, 20)
        XCTAssertEqual(waiting.paid?.currency, "USD")
        XCTAssertNil(rows[0].paid)
    }

    /// «7 دولار» in an expense's words beside a bare 377.22 read as dollars.
    func testAnAmountIsShownWithItsCurrency() {
        func said(_ data: [String: JSONValue], mine: String?) -> String? {
            LogEntryRow.money(LogEntry(id: "e", kind: "expense", text: "سيرفر", at: nil, data: data), mine: mine)
        }
        let paid: [String: JSONValue] = ["amount": .number(377), "currency": .string("EGP"), "paid": .number(7),
                                         "paid_currency": .string("USD")]
        XCTAssertEqual(said(paid, mine: "EGP"), CurrencyRow.said(377, "EGP"))
        XCTAssertEqual(said(["amount": .number(5)], mine: "ILS"), CurrencyRow.said(5, "ILS"))
        XCTAssertEqual(said(["amount": .number(5)], mine: ""), AppLocale.number(5))
        XCTAssertEqual(said(["paid": .number(7), "paid_currency": .string("USD")], mine: "EGP"),
                       CurrencyRow.said(7, "USD"), "its value is not known yet")
        XCTAssertNil(said([:], mine: "EGP"))
    }
}
