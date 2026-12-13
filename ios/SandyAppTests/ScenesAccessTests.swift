import XCTest
@testable import SandyApp

/// Scenes are behind the server's `scenes` switch, off by default: a server that does not
/// send it (before the backend has the switch) keeps them hidden.
final class ScenesAccessTests: XCTestCase {
    func testScenesShowOnlyWhenTheServerTurnsThemOn() {
        XCTAssertFalse(ScenesAccess.shows(on: []), "scenes showed with no switch from the server")
        XCTAssertFalse(ScenesAccess.shows(on: ["tables", "hub"]))
        XCTAssertTrue(ScenesAccess.shows(on: ["scenes"]))
    }
}
