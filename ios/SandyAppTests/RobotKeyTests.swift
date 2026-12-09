import XCTest
@testable import SandyApp

/// The robot screen re-keys her (`POST /api/devices/<id>/rekey`) and says what to do next
/// in the screen's notice.
@MainActor
final class RobotKeyTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testARekeySaysToCallHerWithinTheWindow() async throws {
        StubNetwork.install(json: #"{"ok":true,"window_min":15}"#)
        let store = RobotStore()
        await store.rekey(api: TestClient.make(), nodeId: "abc")
        let sent = try XCTUnwrap(StubNetwork.requests.last)
        XCTAssertEqual(sent.httpMethod, "POST")
        XCTAssertEqual(sent.url?.path, "/api/devices/abc/rekey")
        XCTAssertEqual(store.notice,
                       String(format: LanguageManager.shared.s("robot.rekey.done"), AppLocale.number(15)))
        XCTAssertFalse(store.rekeying)
    }

    func testEachRefusalHasItsOwnLine() async {
        let cases = [(429, "too_many_attempts", "robot.rekey.tooMany"),
                     (404, "not_found", "robot.rekey.notFound"),
                     (500, "server_error", "robot.rekey.failed")]
        for (status, code, key) in cases {
            StubNetwork.install(status: status, json: #"{"error":"\#(code)"}"#)
            let store = RobotStore()
            await store.rekey(api: TestClient.make(), nodeId: "abc")
            XCTAssertEqual(store.notice, LanguageManager.shared.s(key), code)
            XCTAssertFalse(store.rekeying)
        }
    }

    func testNoConnectionSaysSo() async {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let store = RobotStore()
        await store.rekey(api: TestClient.make(), nodeId: "abc")
        XCTAssertEqual(store.notice, LanguageManager.shared.s("robot.rekey.offline"))
    }
}
