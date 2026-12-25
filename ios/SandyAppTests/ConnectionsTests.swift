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

    func testTheServicesAreReadAndFound() async throws {
        let store = ConnectionsStore()
        StubNetwork.install(json: """
        {"services": [{"key": "github", "name": "جيت هاب", "status": "on", "own": false,
                       "manage": "https://github.com/apps/x/installations/new"},
                      {"key": "x1", "name": "notes.example.com", "status": "expired", "own": true}],
         "offered": ["notion"], "groups": [
          {"key": "notes", "name": "ملاحظات", "services": [
            {"key": "notion", "name": "نوشن", "line": "أدوّر بصفحاتك", "words": "notes pages", "status": "off"}]},
          {"key": "code", "name": "برمجة", "services": [
            {"key": "github", "name": "جيت هاب", "line": "مشاريعك", "words": "code", "status": "off"},
            {"key": "sentry", "name": "سنتري", "line": "أخطاء برنامجك", "words": "errors", "status": "not_ready"}]}]}
        """)
        await store.load(api: TestClient.make())
        XCTAssertEqual(store.services.map(\.key), ["github", "x1"])
        XCTAssertNotNil(store.services.first?.manageURL)
        XCTAssertEqual(store.offers.map(\.name), ["نوشن"])
        // What he has is not in the list to pick from again, and one not set up says so.
        XCTAssertEqual(store.list().flatMap(\.services).map(\.key), ["notion", "sentry"])
        XCTAssertFalse(try XCTUnwrap(store.list().last?.services.first).isReady)
        // Found by its line, its words or its group; a group with nothing left goes.
        XCTAssertEqual(store.list(matching: "اخطاء").map(\.key), ["code"])
        XCTAssertEqual(store.list(matching: "Pages ملاحظات").map(\.key), ["notes"])
        XCTAssertTrue(store.list(matching: "bank").isEmpty)

        await store.dismiss(store.offers[0], api: TestClient.make())
        XCTAssertTrue(store.offers.isEmpty)
        XCTAssertEqual(paths().last, "POST /api/connections/dismiss")
    }

    /// GitHub shows her nothing until he picks: the page for it is what comes after connecting.
    func testAfterConnectingHeIsTakenToPickWhatSheSees() async throws {
        StubNetwork.install { request in
            switch request.url?.path {
            case "/api/connections/start": return (200, Data(#"{"url": "https://github.com/login"}"#.utf8))
            case "/api/connections/finish": return (200, Data(#"""
                {"service": {"key": "github", "name": "g", "status": "on", "own": false,
                             "pick": "https://github.com/apps/x/installations/new"}}
                """#.utf8))
            default: return (200, Data("{}".utf8))
            }
        }
        let store = ConnectionsStore()
        let back = try url("sandy://connections/back?state=s&code=c&iss=")
        let done = await store.connect("github", api: TestClient.make()) { _ in back }
        XCTAssertTrue(done)
        XCTAssertEqual(store.next, try url("https://github.com/apps/x/installations/new"))
    }

    /// The button under her reply: his sign-in first, then his line so she goes on; closing the
    /// page sends nothing and leaves the button.
    func testTheButtonUnderHerReplyConnectsThenGoesOn() async throws {
        StubNetwork.install { request in
            switch request.url?.path {
            case "/api/connections/start": return (200, Data(#"{"url": "https://login.example.com/a"}"#.utf8))
            case "/api/connections/finish":
                return (200, Data(#"{"service": {"key": "notion", "name": "n", "status": "on", "own": false}}"#.utf8))
            case "/api/agent/stream": return (200, Data("data: {\"reply\":\"لقيتها\",\"done\":true}\n\n".utf8))
            default: return (200, Data(#"{"ok":true}"#.utf8))
            }
        }
        let api = TestClient.make(), chat = ChatStore(), services = ConnectionsStore()
        let button = ChatPart.connect(label: "اربط نوشن", service: "notion", text: "ربطت نوشن، كمّلي")
        let offer = ChatMessage(role: "sandy", text: "بينفع أربطلك نوشن",
                                parts: [button, .send(label: "لا", text: "لا")])
        chat.messages = [offer]

        let closed = await chat.connect(api: api, button, on: offer.id, through: services) { _ in
            throw CancellationError()
        }
        XCTAssertNil(closed)
        XCTAssertEqual(chat.messages[0].parts.count, 2)
        XCTAssertFalse(paths().contains("POST /api/agent/stream"))

        let back = try url("sandy://connections/back?state=s&code=c&iss=")
        let reply = await chat.connect(api: api, button, on: offer.id, through: services) { _ in back }
        XCTAssertEqual(reply, "لقيتها")
        XCTAssertTrue(chat.messages[0].parts.isEmpty)
        XCTAssertEqual(chat.messages[1].text, "ربطت نوشن، كمّلي")
        for _ in 0..<100 where !paths().contains("GET /api/conversations") {
            try await Task.sleep(for: .milliseconds(20))
        }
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
