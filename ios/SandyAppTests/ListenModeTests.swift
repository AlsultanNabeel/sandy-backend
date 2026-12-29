import XCTest
@testable import SandyApp

/// Listening mode (design phase 8): the server's `mode` frame switches the call screen, the
/// «done» button sends `listen_end` only while listening, and a call that ends leaves it.
@MainActor
final class ListenModeTests: XCTestCase {
    private final class SilentAudio: LiveAudio, @unchecked Sendable {
        var send: ((Data) -> Void)?
        var onLoudness: ((Double) -> Void)?
        var onSpeaking: ((Bool) -> Void)?
        var onLost: (() -> Void)?
        func start(duplex: Bool) throws {}
        func setMuted(_ on: Bool) {}
        func stop() {}
        func enqueuePlayback(_ data: Data) {}
        func flushPlayback() {}
        func markEndTurn() {}
    }

    private func call() -> (GeminiLiveManager, () -> [String]) {
        let call = GeminiLiveManager(audio: SilentAudio())
        var sent: [String] = []
        call.sendText = { sent.append($0) }
        call.handleText(#"{"type":"auth_ok"}"#)
        return (call, { sent })
    }

    func testTheModeFrameSwitchesListening() {
        let (call, _) = call()
        XCTAssertFalse(call.listeningMode)
        call.handleText(#"{"type":"mode","mode":"listen"}"#)
        XCTAssertTrue(call.listeningMode)
        XCTAssertNotNil(call.listeningSince)
        call.handleText(#"{"type":"mode","mode":"talk"}"#)
        XCTAssertFalse(call.listeningMode)
        XCTAssertNil(call.listeningSince)
    }

    func testDoneSendsListenEndOnlyWhileListening() {
        let (call, sent) = call()
        call.endListening()
        XCTAssertEqual(sent(), [])
        call.handleText(#"{"type":"mode","mode":"listen"}"#)
        call.endListening()
        XCTAssertEqual(sent().count, 1)
        let frame = try? JSONSerialization.jsonObject(with: Data(sent()[0].utf8)) as? [String: String]
        XCTAssertEqual(frame, ["type": "listen_end", "by": "button"])
    }

    func testTheCueKeepsTheCallAndAnEndedCallLeavesListening() {
        let (call, _) = call()
        call.handleText(#"{"type":"mode","mode":"listen"}"#)
        call.handleText(#"{"type":"listen_cue"}"#)
        XCTAssertTrue(call.listeningMode)
        XCTAssertEqual(call.phase, .listening)
        call.stop()
        XCTAssertFalse(call.listeningMode)
    }

    func testAnUnknownModeIsTalk() {
        let (call, _) = call()
        call.handleText(#"{"type":"mode","mode":"listen"}"#)
        call.handleText(#"{"type":"mode","mode":"radio"}"#)
        XCTAssertFalse(call.listeningMode)
    }
}
