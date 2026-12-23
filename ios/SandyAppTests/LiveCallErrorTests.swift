import XCTest
@testable import SandyApp

/// The server ends a call by itself (nobody talking, the maximum length, Gemini out of quota or
/// slow, the account busy on another device, the server full). The call screen used to print the
/// raw code it sent.
@MainActor
final class LiveCallErrorTests: XCTestCase {
    func testTheServerEndingTheCallReadsAsASentence() {
        for code in ["call_idle", "call_time_limit", "call_minutes_exceeded", "live_quota", "live_timeout",
                     "live_model_unavailable", "live_error", "server_error", "call_busy", "call_replaced",
                     "server_busy", "listen_idle"] {
            let line = GeminiLiveManager.errorLine(code)
            XCTAssertNotEqual(line, code)
            XCTAssertFalse(line.contains("_"), "\(code) shows as a code: \(line)")
        }
    }

    /// I1-01: the close after the server's own reason replaced it with «the connection dropped».
    func testTheServersReasonStaysAndTheCallIsOver() {
        let live = GeminiLiveManager(audio: SilentAudio())
        live.handleText(#"{"type":"error","msg":"call_time_limit"}"#)
        XCTAssertEqual(live.errorText, LanguageManager.shared.s("sandy.callTimeLimit"))
        XCTAssertFalse(live.inCall)
        XCTAssertEqual(live.phase, .idle)
    }

    func testARestartIsSaidAsOne() {
        let live = GeminiLiveManager(audio: SilentAudio())
        live.handleText(#"{"type":"error","msg":"live_error","why":"restart"}"#)
        XCTAssertEqual(live.errorText, LanguageManager.shared.s("sandy.callRestart"))
        XCTAssertNotEqual(live.errorText, "sandy.callRestart")
    }

    /// X2-02: a dead sign-in showed «auth_fail» and led nowhere.
    func testADeadSignInLeadsToSignIn() {
        let live = GeminiLiveManager(audio: SilentAudio())
        var asked = 0
        live.onSignedOut = { asked += 1 }
        live.handleText(#"{"type":"error","msg":"no_such_code"}"#)
        XCTAssertEqual(asked, 0, "only a dead sign-in signs out")
        XCTAssertFalse(live.errorText.contains("_"))
        live.handleText(#"{"type":"error","msg":"auth_fail"}"#)
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(live.errorText, L10nErrors.s("sessionEnded"))
    }
}

private final class SilentAudio: LiveAudio, @unchecked Sendable {
    var send: ((Data) -> Void)?
    var onMouth: ((CGFloat) -> Void)?
    var onSpeaking: ((Bool) -> Void)?
    var onLost: (() -> Void)?
    func start(duplex: Bool) throws {}
    func stop() {}
    func enqueuePlayback(_ data: Data) {}
    func flushPlayback() {}
    func markEndTurn() {}
}
