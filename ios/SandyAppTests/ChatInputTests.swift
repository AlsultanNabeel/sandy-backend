import XCTest
@testable import SandyApp

/// The chat's input field after a send.
final class ChatInputTests: XCTestCase {
    /// 11 Dec: the line sent stayed in the box, mostly after dictation, whose text committed
    /// after the field was cleared. What the field puts back right after a send is taken out.
    func testTheLineSentComingBackIsAnEcho() {
        let sent = SentEcho(text: "ذكريني بالدوا الساعة تسعة", at: Date())
        XCTAssertTrue(sent.isEcho("ذكريني بالدوا الساعة تسعة"))
        XCTAssertTrue(sent.isEcho(" ذكريني بالدوا الساعة تسعة\n"))
        XCTAssertTrue(sent.isEcho("تسعة"), "a correction landing on its last word")
        XCTAssertTrue(SentEcho(text: "remind me at nine", at: Date()).isEcho("remind me at nine"))
    }

    func testWhatHeTypesNextIsKept() {
        let sent = SentEcho(text: "ذكريني بالدوا", at: Date())
        XCTAssertFalse(sent.isEcho(""))
        XCTAssertFalse(sent.isEcho("ذ"), "one letter is his next line starting")
        XCTAssertFalse(sent.isEcho("شو الطقس"))
        let old = SentEcho(text: "ذكريني بالدوا", at: Date().addingTimeInterval(-5))
        XCTAssertFalse(old.isEcho("ذكريني بالدوا"), "long after the send it is his own")
    }
}
