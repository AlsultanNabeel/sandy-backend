import XCTest
@testable import SandyApp

/// The Services screen behind `connections`: connected only through the service's own page and
/// finished with his session, and disconnected from the screen.
@MainActor
final class ConnectionsTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func paths() -> [String] {
        StubNetwork.requests.map { "\($0.httpMethod ?? "") \($0.url?.path ?? "")" }
    }

    private func url(_ text: String) throws -> URL { try XCTUnwrap(URL(string: text)) }

    func testTheScreenShowsOnlyWithItsSwitch() {
        XCTAssertTrue(ConnectionsAccess.shows(on: ["connections"]))
        XCTAssertFalse(ConnectionsAccess.shows(on: ["browser"]))
    }

    func testTheServicesAreRead() async {
        let store = ConnectionsStore()
        StubNetwork.install(json: """
        {"services": [{"key": "github", "name": "جيت هاب", "status": "on", "own": false,
                       "manage": "https://github.com/apps/x/installations/new"},
                      {"key": "x1", "name": "notes.example.com", "status": "expired", "own": true}]}
        """)
        await store.load(api: TestClient.make())
        XCTAssertEqual(store.known.map(\.key), ["github"])
        XCTAssertNotNil(store.known.first?.manageURL)
        XCTAssertEqual(store.own.map(\.name), ["notes.example.com"])
        XCTAssertTrue(store.own.allSatisfy(\.isConnected))
    }

    func testOnlyTheWayBackWithACodeIsTaken() throws {
        let back = ConnectionReturn(try url("sandy://connections/back?state=s%26x&code=c&iss=https%3A%2F%2Fa.example"))
        XCTAssertEqual(back?.state, "s&x")
        XCTAssertEqual(back?.iss, "https://a.example")
        for other in ["sandy://connections/back?state=s&error=access_denied", "sandy://connections/back?code=c",
                      "sandy://connections?state=s&code=c", "https://connections/back?state=s&code=c"] {
            XCTAssertNil(ConnectionReturn(try url(other)), other)
        }
    }

    func testClosingThePageConnectsNothingAndSaysNothing() async {
        let store = ConnectionsStore()
        StubNetwork.install(json: #"{"url": "https://login.example.com/a"}"#)
        let done = await store.connect("github", api: TestClient.make()) { _ in throw CancellationError() }
        XCTAssertFalse(done)
        XCTAssertEqual(store.notice, "")
        XCTAssertNil(store.busy)
        XCTAssertEqual(paths(), ["POST /api/connections/start"])
    }

    func testAPageThatIsNotSecureIsNeverOpened() async {
        let store = ConnectionsStore()
        StubNetwork.install(json: #"{"url": "http://login.example.com/a"}"#)
        var opened = false
        let done = await store.connect("github", api: TestClient.make()) { page in opened = true; return page }
        XCTAssertFalse(done)
        XCTAssertFalse(opened)
        XCTAssertFalse(store.notice.isEmpty)
    }

    func testARefusalIsTheServersOwnWords() async {
        let store = ConnectionsStore()
        StubNetwork.install(status: 400, json: #"{"error": "bad_url", "message": "That address won't work."}"#)
        let done = await store.connect("nope", api: TestClient.make()) { $0 }
        XCTAssertFalse(done)
        XCTAssertEqual(store.notice, "That address won't work.")
    }

    func testTheLinkInHerReplyOpensTheScreen() throws {
        let router = DeepLinkRouter.shared
        XCTAssertTrue(router.handle(try url("sandy://connections")))
        XCTAssertEqual(router.take(), .connections)
    }
}
