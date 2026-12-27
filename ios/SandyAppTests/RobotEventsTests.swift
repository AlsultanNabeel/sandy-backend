import XCTest
@testable import SandyApp

/// «شو صار عالروبوت؟»: what happened and why, never an inner word.
final class RobotEventsTests: XCTestCase {
    private func title(_ kind: String, _ why: String, _ lang: AppLang = .ar) throws -> String {
        let row = try JSONEncoder().encode(["at": "", "kind": kind, "why": why, "detail": ""])
        return try JSONDecoder().decode(RobotEvent.self, from: row).title(in: lang)
    }

    func testAReasonIsSaidInPlainWords() throws {
        XCTAssertEqual(try title("status", "no_wifi"), "حالته · ما في واي فاي")
        XCTAssertEqual(try title("call", "no_reply", .en), "Call · No reply came")
    }

    func testAnInnerWordIsNeverShown() throws {
        XCTAssertEqual(try title("call", "brand_new_reason"), "مكالمة")
        XCTAssertEqual(try title("online", ""), "رجع للسيرفر")
        XCTAssertFalse(try title("new_kind", "new_reason").contains("_"))
    }
}
