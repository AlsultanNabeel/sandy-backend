import XCTest
@testable import SandyApp

/// The log is one flat run of lines, a day's title or a row: nested, the list counted every line
/// again for each row that scrolled on screen.
final class LogLineTests: XCTestCase {
    private func entry(_ id: String, _ at: String?) -> LogEntry {
        LogEntry(id: id, kind: "note", text: id, at: at)
    }

    func testATitleComesWhereTheDayChanges() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try XCTUnwrap(TimeZone(identifier: "UTC"))
        let lines = LogLine.lines(of: [entry("a", "2026-12-24T18:00:00Z"), entry("b", "2026-12-24T09:00:00Z"),
                                       entry("c", "2026-12-23T09:00:00Z"), entry("d", nil)], calendar: calendar)
        let kinds = lines.map { line -> String in
            if case .entry(let entry) = line { return entry.id }
            return "title"
        }
        XCTAssertEqual(kinds, ["title", "a", "b", "title", "c", "d"])
        XCTAssertEqual(Set(lines.map(\.id)).count, lines.count)
    }
}
