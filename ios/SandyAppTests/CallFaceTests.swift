import XCTest
@testable import SandyApp

/// What she shows on the call screen comes from the server's frames: a scene while a tool works, and
/// the mood of a reply, or the scene of what it did, once the reply has played. A server that sends
/// neither leaves her listening.
@MainActor
final class CallFaceTests: XCTestCase {
    private func call() -> GeminiLiveManager {
        let call = GeminiLiveManager(audio: SilentAudio())
        call.handleText(#"{"type":"auth_ok"}"#)
        return call
    }

    func testTheReplysMoodShowsOnceItHasPlayed() {
        let call = call()
        call.phase = .speaking
        call.handleText(#"{"type":"end_turn","mood":"proud"}"#)
        XCTAssertNil(call.moodAfter, "her mood came over her words")
        call.phase = .listening
        XCTAssertEqual(call.moodAfter, "proud")
        call.phase = .speaking
        XCTAssertNil(call.moodAfter)
        call.phase = .listening
        XCTAssertNil(call.moodAfter, "an old reply's mood came back")
    }

    func testTheReplysMoodGoesAfterAMoment() async throws {
        let call = call()
        call.handleText(#"{"type":"end_turn","mood":"love"}"#)
        XCTAssertEqual(call.moodAfter, "love")
        try await Task.sleep(for: GeminiLiveManager.moodAfterFor + .milliseconds(300))
        XCTAssertNil(call.moodAfter)
    }

    func testAScenePlaysOnceForEachWork() {
        let call = call()
        for _ in 0..<3 { call.handleText(#"{"type":"working","scene":"searching"}"#) }
        XCTAssertEqual(call.scene?.name, "searching")
        XCTAssertEqual(call.scene?.id, 1, "the frame said again started it again")
        call.phase = .speaking
        call.handleText(#"{"type":"end_turn","mood":"happy","scene":"reminder_added"}"#)
        XCTAssertEqual(call.scene?.name, "searching", "a scene came over her words")
        call.phase = .listening
        XCTAssertEqual(call.scene?.name, "reminder_added")
        XCTAssertNil(call.moodAfter)
    }

    func testCutShortSheShowsNothingOfThatReply() {
        let call = call()
        call.phase = .speaking
        call.handleText(#"{"type":"end_turn","mood":"proud"}"#)
        call.handleText(#"{"type":"interrupted"}"#)
        call.phase = .listening
        XCTAssertNil(call.moodAfter)
    }

    func testAnOlderServerLeavesHerListening() {
        let call = call()
        call.handleText(#"{"type":"working"}"#)
        call.handleText(#"{"type":"end_turn"}"#)
        XCTAssertNil(call.scene)
        XCTAssertNil(call.moodAfter)
    }
}
