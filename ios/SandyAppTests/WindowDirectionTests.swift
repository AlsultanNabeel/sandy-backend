import SwiftUI
import XCTest
@testable import SandyApp

/// A sheet takes its direction from the window: it follows the app's language, not the phone's.
@MainActor
final class WindowDirectionTests: XCTestCase {
    func testTheWindowTakesTheAppsDirectionAndChangesWithIt() throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        let setter = WindowDirection.Setter()
        setter.direction = .rightToLeft
        window.addSubview(setter)
        XCTAssertEqual(window.traitCollection.layoutDirection, .rightToLeft)
        setter.direction = .leftToRight
        XCTAssertEqual(window.traitCollection.layoutDirection, .leftToRight)
    }
}
