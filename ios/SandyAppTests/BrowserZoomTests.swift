import XCTest
@testable import SandyApp

/// Sandy's browser screen: pinch to zoom on the page, and it alone turns with the phone.
@MainActor
final class BrowserZoomTests: XCTestCase {
    override func tearDown() async throws {
        while Orientation.turning > 0 { Orientation.ended() }
    }

    func testTheAppStandsUprightButOnTheBrowserScreen() {
        let app = AppDelegate()
        XCTAssertEqual(app.application(UIApplication.shared, supportedInterfaceOrientationsFor: nil), .portrait)
        Orientation.began()
        XCTAssertEqual(app.application(UIApplication.shared, supportedInterfaceOrientationsFor: nil), .allButUpsideDown)
        Orientation.ended()
        XCTAssertEqual(app.application(UIApplication.shared, supportedInterfaceOrientationsFor: nil), .portrait,
                       "left the browser, every other screen is upright again")
    }

    func testTwoBrowserScreensOneOverTheOtherKeepItTurningUntilBothLeave() {
        Orientation.began()
        Orientation.began()
        Orientation.ended()
        XCTAssertEqual(Orientation.allowed, .allButUpsideDown)
        Orientation.ended()
        Orientation.ended()
        XCTAssertEqual(Orientation.allowed, .portrait)
        XCTAssertEqual(Orientation.turning, 0)
    }

    func testTheAppDeclaresLandscapeSoTheBrowserMayTurn() throws {
        let declared = try XCTUnwrap(
            Bundle.main.object(forInfoDictionaryKey: "UISupportedInterfaceOrientations") as? [String])
        XCTAssertTrue(declared.contains("UIInterfaceOrientationLandscapeLeft"))
        XCTAssertTrue(declared.contains("UIInterfaceOrientationPortrait"))
    }

    func testAPinchStaysBetweenThePageAndFourTimesIt() {
        var zoom = Zoom()
        zoom.pinched(to: 9)
        XCTAssertEqual(zoom.scale, Zoom.most)
        zoom.pinched(to: 0.3)
        XCTAssertEqual(zoom.scale, 1)
    }

    func testMovingAZoomedPageNeverShowsPastItsEdge() {
        var zoom = Zoom()
        let size = CGSize(width: 400, height: 800)
        zoom.moved(to: CGSize(width: 50, height: 50), in: size)
        XCTAssertEqual(zoom.offset, .zero, "at its own size it does not move")
        zoom.pinched(to: 2)
        zoom.moved(to: CGSize(width: 1000, height: -1000), in: size)
        XCTAssertEqual(zoom.offset, CGSize(width: 200, height: -400))
        zoom.pinched(to: 1)
        XCTAssertEqual(zoom.offset, .zero, "back to its size, back in its place")
    }
}
