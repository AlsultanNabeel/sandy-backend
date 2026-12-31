import XCTest
@testable import SandyApp

/// «شو صار عالروبوت؟»: what happened and why, never an inner word.
final class RobotEventsTests: XCTestCase {
    private func title(_ kind: String, _ why: String, _ lang: AppLang = .ar) throws -> String {
        let row = try JSONEncoder().encode(["at": "", "kind": kind, "why": why, "detail": ""])
        return try JSONDecoder().decode(RobotEvent.self, from: row).title(in: lang)
    }

    func testAReasonIsSaidInPlainWords() throws {
        XCTAssertEqual(try title("status", "no_wifi"), "حالته · ما في واي فاي")
        XCTAssertEqual(try title("call", "no_reply", .en), "Call · No reply came")
    }

    func testAnInnerWordIsNeverShown() throws {
        XCTAssertEqual(try title("call", "brand_new_reason"), "مكالمة")
        XCTAssertEqual(try title("online", ""), "رجع للسيرفر")
        XCTAssertFalse(try title("new_kind", "new_reason").contains("_"))
    }

    @MainActor
    func testWhatHappenedIsUnderItsDayInOrder() throws {
        let iso = ISO8601DateFormatter()
        let noon = Calendar.current.startOfDay(for: Date()).addingTimeInterval(12 * 3600)
        let rows = [0.0, -3600, -86_400].map { ["at": iso.string(from: noon.addingTimeInterval($0)), "kind": "status"] }
        let events = try JSONDecoder().decode([RobotEvent].self, from: JSONEncoder().encode(rows))
        let days = RobotEventsView.byDay(events, .shared)
        XCTAssertEqual(days.map(\.events.count), [2, 1])
        XCTAssertEqual(days.first?.day, LanguageManager.shared.s("blocks.detail.today"))
    }

    /// One line says she is on and how well she hears the Wi-Fi, or since when she is off.
    @MainActor
    func testHerStateIsOneLine() {
        let lang = LanguageManager.shared
        func node(online: Bool, seen: Date? = nil, rssi: Int? = nil) -> RobotLiveNode {
            RobotLiveNode(nodeId: "n1", label: "", online: online, lastSeen: seen, firmwareVersion: "", mood: nil,
                          rssi: rssi, ssid: nil, volume: nil)
        }
        XCTAssertEqual(RobotStatus.line(node(online: true)), lang.s("robot.status.online"))
        XCTAssertTrue(RobotStatus.line(node(online: true, rssi: -60)).hasSuffix(lang.s("robot.live.wifi.good")))
        XCTAssertEqual(RobotStatus.line(node(online: false)), lang.s("robot.status.offline"))
        let now = Date()
        XCTAssertTrue(RobotStatus.line(node(online: false, seen: now.addingTimeInterval(-7200)), now: now)
            .contains(AppLocale.span(7200)))
    }
}
