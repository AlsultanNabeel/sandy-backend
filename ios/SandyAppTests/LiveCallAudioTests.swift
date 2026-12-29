import XCTest
@testable import SandyApp

/// M6: the call's sound failing to start left the socket open, the call bar up and the mic
/// taps on, so the next call put a second tap on the bus, which raises.
/// M7: an interruption that did not end well left the call «listening» on a dead mic.
@MainActor
final class LiveCallAudioTests: XCTestCase {
    /// Touched only on the main actor by these tests.
    private final class FakeAudio: LiveAudio, @unchecked Sendable {
        var send: ((Data) -> Void)?
        var onLoudness: ((Double) -> Void)?
        var onSpeaking: ((Bool) -> Void)?
        var onLost: (() -> Void)?
        var fails = false
        var stops = 0
        var mutes: [Bool] = []
        func setMuted(_ on: Bool) { mutes.append(on) }
        func start(duplex: Bool) throws {
            if fails { throw NSError(domain: "audio", code: 1) }
        }
        func stop() { stops += 1 }
        func enqueuePlayback(_ data: Data) {}
        func flushPlayback() {}
        func markEndTurn() {}
    }

    func testSoundThatDoesNotStartEndsTheWholeCall() {
        let audio = FakeAudio()
        audio.fails = true
        let call = GeminiLiveManager(audio: audio)
        call.handleText(#"{"type":"auth_ok","duplex":true}"#)
        XCTAssertEqual(audio.stops, 1, "what the failed start set up was left behind")
        XCTAssertFalse(call.inCall)
        XCTAssertEqual(call.phase, .idle)
        XCTAssertFalse(call.errorText.isEmpty)
    }

    func testSoundLostAfterAnInterruptionEndsTheCall() async {
        let audio = FakeAudio()
        let call = GeminiLiveManager(audio: audio)
        call.handleText(#"{"type":"auth_ok"}"#)
        XCTAssertEqual(call.phase, .listening)
        audio.onLost?()
        for _ in 0..<20 where call.phase != .idle { try? await Task.sleep(nanoseconds: 20_000_000) }
        XCTAssertEqual(call.phase, .idle, "the call stayed «listening» with no sound")
        XCTAssertEqual(audio.stops, 1)
        XCTAssertFalse(call.errorText.isEmpty)
    }

    /// His mute button silences the mic only; the call goes on, and the next one starts open.
    func testMutingSilencesTheMicUntilItIsOnAgainOrTheCallEnds() {
        let audio = FakeAudio()
        let call = GeminiLiveManager(audio: audio)
        call.begin(baseURL: "https://example.test", token: "t")
        call.handleText(#"{"type":"auth_ok"}"#)
        call.muted = true
        XCTAssertEqual(audio.mutes.last, true)
        XCTAssertTrue(call.inCall)
        XCTAssertEqual(call.phase, .listening)
        call.stop()
        XCTAssertFalse(call.muted)
        XCTAssertEqual(audio.mutes.last, false)
    }
}
