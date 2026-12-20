import XCTest
@testable import SandyApp

/// Her moves' page as the server sends it (`/api/idle`): the settings read, a quiet time in the
/// past is no quiet, a locked move says when it comes, and the page shows only with its switch.
final class IdleSettingsTests: XCTestCase {
    private let json = """
    {"on": true, "talk": false, "pace": "lively", "paces": ["calm", "normal", "lively"],
     "muted_until": "2026-12-16T09:00:00+00:00", "birthday": {"month": 11, "day": 3},
     "coming": {"at": "2026-12-16T08:00:00.123+00:00", "eta": "2026-12-16T08:30:00+00:00"},
     "days": 3, "robot": true, "moments": ["bored", "welcome"],
     "moves": [{"name": "wink", "label": "Wink", "day": 0, "unlocked": true},
               {"name": "nod", "label": "Nod", "day": 14, "unlocked": false}]}
    """

    func testThePageReads() throws {
        let s = try JSONDecoder().decode(IdleSettings.self, from: Data(json.utf8))
        XCTAssertEqual(s.pace, "lively")
        XCTAssertFalse(s.talk)
        XCTAssertEqual(s.birthday, IdleSettings.Birthday(month: 11, day: 3))
        XCTAssertNotNil(s.coming?.eta)
        XCTAssertEqual(s.moves.map(\.name), ["wink", "nod"])
        XCTAssertEqual(s.moves.filter(\.unlocked).count, 1)
        XCTAssertEqual(s.moments, ["bored", "welcome"])
    }

    func testQuietOnlyTillItsTime() throws {
        let s = try JSONDecoder().decode(IdleSettings.self, from: Data(json.utf8))
        let until = try XCTUnwrap(s.mutedUntil)
        XCTAssertFalse(s.moving(at: until.addingTimeInterval(-60)))
        XCTAssertTrue(s.moving(at: until.addingTimeInterval(60)))
    }

    func testAnEmptyPageStillReads() throws {
        let s = try JSONDecoder().decode(IdleSettings.self, from: Data("{}".utf8))
        XCTAssertTrue(s.on)
        XCTAssertTrue(s.talk)
        XCTAssertEqual(s.pace, "always")
        XCTAssertNil(s.birthday)
        XCTAssertNil(s.mutedUntil)
        XCTAssertTrue(s.moves.isEmpty)
    }

    func testOnlyWithTheSwitch() {
        XCTAssertTrue(IdleAccess.shows(on: ["idle_life"]))
        XCTAssertFalse(IdleAccess.shows(on: ["radio"]))
    }
}
