import XCTest
@testable import SandyApp

/// His «reply on the robot» switch (`RobotVoice`): read from a reply and from a call's frame, and
/// the phone stays quiet for a reply the robot already said.
@MainActor
final class RobotVoiceTests: XCTestCase {
    private func done(_ text: String) -> ChatReply {
        let obj = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? [:]
        return APIClient.doneReply(obj)
    }

    func testAReplyCarriesWhatTheRobotDid() {
        XCTAssertEqual(done(#"{"reply":"هلا","robot_voice":{"spoken":true}}"#).robotVoice,
                       RobotVoiceHeard(spoken: true, why: ""))
        XCTAssertEqual(done(#"{"reply":"هلا","robot_voice":{"spoken":false,"why":"offline"}}"#).robotVoice?.lineKey,
                       "chat.robotVoice.offline")
        XCTAssertNil(done(#"{"reply":"هلا"}"#).robotVoice)
        XCTAssertNil(done(#"{"reply":"هلا","robot_voice":"yes"}"#).robotVoice)
    }

    func testTheSwitchFollowsEachReply() {
        let voice = RobotVoice()
        voice.heard(RobotVoiceHeard(spoken: true, why: ""))
        XCTAssertTrue(voice.on)
        XCTAssertTrue(voice.spokeLast)
        voice.heard(RobotVoiceHeard(spoken: false, why: "offline"))
        XCTAssertTrue(voice.on)
        XCTAssertFalse(voice.spokeLast, "a reply the robot did not say is read on the phone")
        XCTAssertEqual(voice.why, "offline")
        voice.heard(nil)
        XCTAssertFalse(voice.on, "turned off by talk shows with the next reply")
    }

    func testTheCallsFrame() {
        let voice = RobotVoice()
        voice.callFrame(["type": "robot_voice", "on": true])
        XCTAssertTrue(voice.on && voice.onCall)
        voice.callFrame(["type": "robot_voice", "on": false, "why": "offline"])
        XCTAssertTrue(voice.on)
        XCTAssertFalse(voice.onCall)
        XCTAssertEqual(voice.why, "offline")
        voice.callFrame(["type": "robot_voice", "on": false])
        XCTAssertFalse(voice.on)
        voice.callEnded()
        XCTAssertFalse(voice.onCall)
    }
}
