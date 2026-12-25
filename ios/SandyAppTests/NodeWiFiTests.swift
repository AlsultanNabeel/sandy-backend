import XCTest
@testable import SandyApp

/// After a network change the screen judged success from the node it was opened with, an
/// old copy: a move that worked read as «rolled back».
final class NodeWiFiTests: XCTestCase {
    private func node(ssid: String, seen: Date = Date()) throws -> NodeItem {
        let rows = try JSONSerialization.data(withJSONObject: ["ssid": ssid])
        let tele = NodeTelemetry(try JSONSerialization.jsonObject(with: rows) as? [String: Any])
        return NodeItem(nodeId: "abc", label: "", capabilities: [], outputs: [], firmwareVersion: "",
                        online: true, lastSeen: ISO8601DateFormatter().string(from: seen), pairedAt: "",
                        telemetry: tele)
    }

    func testTheResultIsReadFromTheFreshNode() throws {
        let sent = Date().addingTimeInterval(-55)
        func outcome(_ fresh: NodeItem?, from before: String = "Home") -> NodeWiFiView.Outcome {
            NodeWiFiView.outcome(of: "Office", from: before, sentAt: sent, fresh: fresh)
        }
        XCTAssertEqual(outcome(try node(ssid: "Office")), .moved)
        XCTAssertEqual(outcome(try node(ssid: "Home")), .rolledBack)
        XCTAssertEqual(outcome(nil), .unsure)
        // The same network again with a wrong password: its name proves nothing.
        XCTAssertEqual(outcome(try node(ssid: "Office"), from: "Office"), .unsure)
        // No beat since it was sent, or only the last one before it switched.
        XCTAssertEqual(outcome(try node(ssid: "Home", seen: sent.addingTimeInterval(-5))), .unsure)
        XCTAssertEqual(outcome(try node(ssid: "Home", seen: sent.addingTimeInterval(4))), .unsure)
    }

    /// Final audit: the reason was looked for in the words shown, not the server's code, so every
    /// refusal read as a general failure.
    @MainActor
    func testARefusalSaysWhy() {
        let lang = LanguageManager.shared
        for (code, key) in ["bad_password": "wifi.err.badPassword", "not_sent": "wifi.err.notSent",
                            "not_yours": "wifi.err.notYours", "too_long": "wifi.err.tooLong"] {
            let error = APIError(message: L10nErrors.s("failed"), code: code, kind: .server, status: 400)
            XCTAssertEqual(NodeWiFiView.reason(error), lang.s(key))
        }
        XCTAssertEqual(NodeWiFiView.reason(APIError(message: "x", code: "new_one", kind: .server)), "x")
    }
}
