import XCTest

/// The app's start, timed by Xcode's own launch metric for the gate's speed level
/// (`scripts/gate`, `app: start`). It opens to the sign-in screen: no account, no server.
final class SandyAppUITests: XCTestCase {

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testLaunchPerformance() throws {
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            XCUIApplication().launch()
        }
    }
}
