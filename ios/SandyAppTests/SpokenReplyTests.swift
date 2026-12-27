import XCTest
@testable import SandyApp

/// What of a reply is read aloud, and that all of a long one is.
@MainActor
final class SpokenReplyTests: XCTestCase {
    func testMarksLinksAndCodeAreNotRead() {
        let reply = """
        **مهم:** شوف [الموقع](https://a.b/c?x=1) و`print`

        ```python
        x = 1
        ```

        - حليب
        - خبز

        https://example.com/long/path
        """
        let said = SpokenReply.words(reply)
        XCTAssertEqual(said, "مهم: شوف الموقع وprint\nحليب\nخبز")
    }

    func testALongReplyIsReadToItsEndInPieces() {
        let sentence = "هاي جملة عن مشوار بكرا عالسوق مع أحمد وليلى. "
        let reply = String(repeating: sentence, count: 60)
        let pieces = SpokenReply.pieces(reply)
        XCTAssertGreaterThan(pieces.count, 2)
        XCTAssertLessThanOrEqual(pieces[0].count, SpokenReply.firstPiece)
        XCTAssertTrue(pieces.allSatisfy { $0.count <= SpokenReply.piece && $0.hasSuffix(".") })
        XCTAssertEqual(pieces.joined(separator: " "), reply.trimmingCharacters(in: .whitespaces))
    }

    func testOneWordWithNoBreakIsStillCut() {
        let pieces = SpokenReply.pieces(String(repeating: "ا", count: 1500))
        XCTAssertEqual(pieces.joined().count, 1500)
    }

    func testAReplyWithNothingToReadHasNoPieces() {
        XCTAssertTrue(SpokenReply.pieces("```\nx = 1\n```").isEmpty)
    }
}
