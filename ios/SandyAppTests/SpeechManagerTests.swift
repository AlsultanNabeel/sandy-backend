import XCTest
import AVFoundation
@testable import SandyApp

/// M8: reading a reply aloud during a live call switched the shared audio session to
/// playback, which silenced the call's mic.
@MainActor
final class SpeechManagerTests: XCTestCase {
    func testAReplyIsNotReadDuringALiveCall() throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .voiceChat)
        let speech = SpeechManager(callActive: { true })
        speech.playReply(wav: nil, fallbackText: "تمام، ضفتها", localeID: "ar-SA")
        XCTAssertEqual(session.category, .playAndRecord, "the call's audio session was taken for the reply")
        XCTAssertEqual(session.mode, .voiceChat)
    }

    /// I2-05: her voice for an old reply landed after the next line was sent, or the chat left.
    func testAReplyStillOnItsWayIsNotReadOnceStopped() async throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.ambient, mode: .default)
        let speech = SpeechManager(callActive: { false })
        speech.readReply("رد قديم", localeID: "ar-SA") {
            try? await Task.sleep(nanoseconds: 200_000_000)
            return nil
        }
        speech.stopSpeaking()
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertEqual(session.category, .ambient, "the old reply was read")
    }
}
