import XCTest
@testable import SandyApp

/// A listening session as the server sends it (`/api/listen`): its tasks, which are left, and a
/// session with no summary still reads.
final class ListenSessionTests: XCTestCase {
    func testASessionReadsWithItsTasks() throws {
        let json = """
        {"id": "s1", "status": "ended", "channel": "robot", "started_at": "2026-12-16T10:00:00+00:00",
         "minutes": 10, "title": "Project", "summary": "Due Thursday.", "points": ["Thursday"],
         "tasks": [{"n": 1, "text": "Hand it in", "due": "Thursday", "added": true},
                   {"n": 2, "text": "Book the room", "due": "", "added": false}]}
        """
        let s = try JSONDecoder().decode(ListenSession.self, from: Data(json.utf8))
        XCTAssertFalse(s.saved)
        XCTAssertEqual(s.tasksLeft.map(\.n), [2])
        XCTAssertTrue(s.lines.isEmpty)
    }

    func testNoSummaryStillReads() throws {
        let json = #"{"id": "s2", "status": "saved", "lines": ["hello"]}"#
        let s = try JSONDecoder().decode(ListenSession.self, from: Data(json.utf8))
        XCTAssertTrue(s.saved)
        XCTAssertEqual(s.title, "")
        XCTAssertEqual(s.lines, ["hello"])
        XCTAssertTrue(s.tasks.isEmpty)
    }
}
