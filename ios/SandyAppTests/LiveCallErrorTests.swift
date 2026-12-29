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
                     "server_busy", "listen_idle", "update_app", "consent_needed"] {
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

    /// She hung up when he asked: her goodbye plays to its end here, then the call is over with no
    /// failure said, the screen is told to close, and the line closing after it dials nothing.
    func testHerGoodbyePlaysThenTheCallClosesAndIsNotDialledAgain() {
        let live = GeminiLiveManager(audio: SilentAudio())
        var dialled = 0
        live.dial = { _, _ in dialled += 1 }
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"auth_ok"}"#)
        live.phase = .speaking
        live.handleText(#"{"type":"ended","why":"user_ended"}"#)
        XCTAssertTrue(live.inCall, "cut before her goodbye finished playing")
        XCTAssertFalse(live.saidGoodbye)
        live.dropped()                       // the server closes the line right after
        live.phase = .listening              // her last word played
        XCTAssertFalse(live.inCall)
        XCTAssertTrue(live.saidGoodbye)
        XCTAssertEqual(live.errorText, "", "an ending he asked for is no failure")
        XCTAssertEqual(dialled, 0)
        XCTAssertEqual(live.phase, .idle)
    }

    func testWhenSheIsAlreadyQuietItClosesAtOnce() {
        let live = GeminiLiveManager(audio: SilentAudio())
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"auth_ok"}"#)
        live.handleText(#"{"type":"ended","why":"user_ended"}"#)
        XCTAssertFalse(live.inCall)
        XCTAssertTrue(live.saidGoodbye)
        live.begin(baseURL: "https://example.com", token: "t")
        XCTAssertFalse(live.saidGoodbye, "a new call starts fresh")
    }

    /// I1-11: «end» tapped as the server answered: the late answer opened the mic again.
    func testAnAnswerAfterHangingUpOpensNothing() {
        let audio = SilentAudio()
        let live = GeminiLiveManager(audio: audio)
        live.begin(baseURL: "https://example.com", token: "t")
        live.stop()
        live.handleText(#"{"type":"auth_ok","duplex":true}"#)
        XCTAssertEqual(audio.starts, 0)
        XCTAssertEqual(live.phase, .idle)
        XCTAssertFalse(live.inCall)
    }

    /// I1-03: a drop ended the call for good. It is dialled again on the same screen, three times.
    func testADroppedLineIsDialledAgainThenSaidLost() async throws {
        let live = GeminiLiveManager(audio: SilentAudio())
        var dialled = 0
        live.dial = { _, _ in dialled += 1 }
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"auth_ok"}"#)
        live.dropped()
        XCTAssertTrue(live.inCall)
        XCTAssertEqual(live.phase, .connecting)
        XCTAssertEqual(live.errorText, "")
        try await Task.sleep(for: .milliseconds(1300))
        XCTAssertEqual(dialled, 1)
        live.handleText(#"{"type":"auth_ok"}"#)
        XCTAssertEqual(live.phase, .listening)
        live.dropped()
        live.dropped()
        XCTAssertTrue(live.inCall)
        live.dropped()
        XCTAssertFalse(live.inCall)
        XCTAssertEqual(live.errorText, L10nErrors.s("liveConnectionLost"))
        XCTAssertEqual(live.phase, .idle)
    }

    func testACallThatNeverStartedIsNotDialledAgain() {
        let live = GeminiLiveManager(audio: SilentAudio())
        live.begin(baseURL: "https://example.com", token: "t")
        live.dropped()
        XCTAssertFalse(live.inCall)
        XCTAssertEqual(live.errorText, L10nErrors.s("liveConnectionLost"))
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
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"error","msg":"auth_fail"}"#)
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(live.errorText, L10nErrors.s("sessionEnded"))
    }

    /// Too old an app for the server: the call says so and the app goes to the update screen.
    func testTooOldAnAppIsToldToUpdate() {
        let live = GeminiLiveManager(audio: SilentAudio())
        var asked = 0
        live.onUpdateRequired = { asked += 1 }
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"error","msg":"update_app"}"#)
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(live.errorText, L10nUpdate.s("line"))
        XCTAssertFalse(live.inCall)
    }

    /// No yes to the AI services yet: the call says so and the app goes to the consent screen.
    func testNoConsentYetLeadsToTheConsentScreen() {
        let live = GeminiLiveManager(audio: SilentAudio())
        var asked = 0
        live.onConsentNeeded = { asked += 1 }
        live.begin(baseURL: "https://example.com", token: "t")
        live.handleText(#"{"type":"error","msg":"consent_needed"}"#)
        XCTAssertEqual(asked, 1)
        XCTAssertEqual(live.errorText, L10nErrors.s("consentNeeded"))
        XCTAssertFalse(live.inCall)
    }
}

/// A call's sound that makes none; it counts its starts.
final class SilentAudio: LiveAudio, @unchecked Sendable {
    var send: ((Data) -> Void)?
    var onLoudness: ((Double) -> Void)?
    var onSpeaking: ((Bool) -> Void)?
    var onLost: (() -> Void)?
    var starts = 0
    func start(duplex: Bool) throws { starts += 1 }
    func setMuted(_ on: Bool) {}
    func stop() {}
    func enqueuePlayback(_ data: Data) {}
    func flushPlayback() {}
    func markEndTurn() {}
}
