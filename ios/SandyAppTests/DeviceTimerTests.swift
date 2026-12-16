import XCTest
@testable import SandyApp

/// The timed device commands on Home control: only the ones he asked for, soonest first.
final class DeviceTimerTests: XCTestCase {
    private func scene(_ id: String, at: String, payload: [String: JSONValue]) -> ScheduleItem {
        ScheduleItem(id: id, kind: "scene", text: "", fireAt: at, recurrence: nil, status: "pending", payload: payload)
    }

    func testOnlyAskedTimersShowSoonestFirst() {
        let timers = DeviceTimer.make([
            scene("late", at: "2026-12-16T22:00:00Z",
                  payload: ["device": .string("ac"), "value": .string("off"), "asked": .bool(true)]),
            scene("soon", at: "2026-12-16T20:00:00.5+00:00",
                  payload: ["device": .string("lamp"), "value": .string("30"), "asked": .bool(true)]),
            scene("revert", at: "2026-12-16T19:00:00Z",                      // a scene's own revert
                  payload: ["device": .string("lamp"), "value": .string("off")]),
            scene("nodevice", at: "2026-12-16T19:00:00Z", payload: ["asked": .bool(true)]),
            ScheduleItem(id: "r", kind: "reminder", text: "x", fireAt: "2026-12-16T19:00:00Z",
                         recurrence: nil, status: "pending", payload: ["asked": .bool(true)]),
        ])
        XCTAssertEqual(timers.map(\.id), ["soon", "late"])
        XCTAssertEqual(timers.first?.value, "30")
        XCTAssertEqual(timers.last?.device, "ac")
    }
}
