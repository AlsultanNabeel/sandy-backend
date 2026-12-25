import XCTest
@testable import SandyApp

/// Audit batch four, L10: a long sentence sent with no network was wiped from the field.
final class AskBarTests: XCTestCase {
    func testAFailedSendGivesTheWordsBack() {
        XCTAssertEqual(AskBar.textAfterFailure(sent: "ذكّريني بالدوا الساعة تسعة", typed: ""),
                       "ذكّريني بالدوا الساعة تسعة")
    }

    func testWordsTypedSinceAreKept() {
        XCTAssertEqual(AskBar.textAfterFailure(sent: "قديم", typed: "جديد"), "جديد")
    }

    /// Final audit: of several lines past their window only the last came back, and none when
    /// something was typed.
    func testEveryExpiredLineComesBack() {
        XCTAssertEqual(AskBar.textWithExpired(["صرفت خمسين"], typed: ""), "صرفت خمسين")
        XCTAssertEqual(AskBar.textWithExpired(["أول", "تاني"], typed: "جديد"), "أول\nتاني\nجديد")
    }
}
