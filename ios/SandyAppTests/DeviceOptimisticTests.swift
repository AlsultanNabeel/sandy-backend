import XCTest
@testable import SandyApp

/// A switch flipped on stays on while its command is on the way: a refresh that answered
/// with the old state (the robot test screen polls every five seconds) used to flip it back.
@MainActor
final class DeviceOptimisticTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    /// I3-01: with no network the light stayed shown as on though nothing was sent.
    func testACommandThatDidNotGoIsPutBack() async throws {
        StubNetwork.install { request in
            request.url?.path == "/api/devices"
                ? (200, Data((#"{"items":[{"name":"lamp","label":"ضو","control_type":"switch","state":"off","# +
                    #""transport":{}}]}"#).utf8))
                : (200, Data(#"{"items":[]}"#.utf8))
        }
        let api = TestClient.make()
        let store = DevicesStore()
        await store.load(api: api)
        let lamp = try XCTUnwrap(store.devices.first)
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        store.control(api: api, device: lamp, action: "on")
        XCTAssertEqual(store.devices.first?.state, "on")
        for _ in 0..<100 where store.devices.first?.state == "on" { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertEqual(store.devices.first?.state, "off", "the screen says a light is on and nothing was sent")
        XCTAssertFalse(store.notice.isEmpty)
    }

    func testARefreshDuringACommandKeepsWhatWasAsked() async throws {
        StubNetwork.install { request in
            let path = request.url?.path ?? ""
            if request.httpMethod == "POST" {
                return (200, Data(#"{"ok":true,"sent":true}"#.utf8))
            }
            if path == "/api/devices" {
                return (200, Data((#"{"items":[{"name":"lamp","label":"ضو","control_type":"switch","state":"off","# +
                    #""transport":{}}]}"#).utf8))
            }
            return (200, Data(#"{"items":[]}"#.utf8))
        }
        StubNetwork.delay("POST", by: 1.0)                    // the command is slow
        let api = TestClient.make()
        let store = DevicesStore()
        await store.load(api: api)
        let lamp = try XCTUnwrap(store.devices.first)
        store.control(api: api, device: lamp, action: "on")
        await store.load(api: api)                            // answers «off»: the old state
        XCTAssertEqual(store.devices.first?.state, "on", "the refresh undid the switch")

        // Once the slow command lands the store reloads (devices and nodes) by itself. Waited
        // for here: left running, those two requests landed in whichever test came next and
        // were counted as its own (ItemPagesTests saw four requests where it made two).
        let reloaded = { StubNetwork.requests.filter { $0.url?.path == "/api/devices" }.count >= 3
                         && StubNetwork.requests.filter { $0.url?.path == "/api/nodes" }.count >= 3 }
        for _ in 0..<60 where !reloaded() { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertTrue(reloaded(), "the reload after the command never came")
    }
}
