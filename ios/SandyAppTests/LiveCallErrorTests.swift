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
}
