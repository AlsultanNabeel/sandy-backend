import XCTest
@testable import SandyApp

/// A robot part's menu offered edit (which did nothing) and delete (which came back with
/// the next heartbeat); now it renames.
@MainActor
final class RobotPartsTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testRenamingARobotPartSendsTheNewLabel() async throws {
        StubNetwork.install { _ in (200, Data(#"{"ok":true,"items":[]}"#.utf8)) }
        let part = DeviceItem(name: "sandy_head", label: "رقبة ساندي", room: "", controlType: "dimmer",
                              transport: DeviceTransport.from([:]), meta: [:], state: "",
                              online: true, lastSeen: "")
        try await DevicesStore().rename(api: TestClient.make(), device: part, label: "راسها")
        let patch = try XCTUnwrap(StubNetwork.requests.first { $0.httpMethod == "PATCH" })
        XCTAssertEqual(patch.url?.path, "/api/devices/sandy_head")
        let body = try JSONSerialization.jsonObject(with: StubNetwork.body(of: patch)) as? [String: Any]
        XCTAssertEqual(body?["label"] as? String, "راسها")
    }

    /// Her look has its switch on the robot screen, so the body test does not list it again; a part
    /// no screen knows still shows there.
    func testHerLookHasOnePlaceAndAnUnknownPartIsNotLost() {
        let parts = [RobotPart.newLook, RobotPart.volume, "sandy_near"].map {
            DeviceItem(name: $0, label: $0, room: "", controlType: "switch", transport: DeviceTransport.from([:]),
                       meta: [:], state: "off", online: true, lastSeen: "")
        }
        XCTAssertEqual(RobotTestView.unplaced(parts).map(\.name), ["sandy_near"])
    }
}
