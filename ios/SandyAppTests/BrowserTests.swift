import XCTest
@testable import SandyApp

/// Phase seven: the browser's screens behind the `browser` switch: the sites and their level,
/// «طلّعها», «Sandy's browser», the emergency stop, and the links in Sandy's replies.
@MainActor
final class BrowserTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func paths() -> [String] {
        StubNetwork.requests.map { "\($0.httpMethod ?? "") \($0.url?.path ?? "")" }
    }

    func testAFinishedJobIsNotHeadedWhyItStopped() throws {
        func job(_ status: String) throws -> BrowserJobView {
            try JSONDecoder().decode(BrowserJobView.self, from: Data(
                #"{"id":"j","open":false,"thread":"","ask":null,"status":"\#(status)","ended":"تم"}"#.utf8))
        }
        XCTAssertEqual(BrowserEndedView.heading(try job("done")), "browser.endedDone")
        XCTAssertEqual(BrowserEndedView.heading(try job("failed")), "browser.endedWhy")
        XCTAssertEqual(BrowserEndedView.heading(try job("stopped")), "browser.endedWhy")
        for lang in [AppLang.ar, AppLang.en] {
            XCTAssertNotEqual(translate(lang, "browser.endedDone"), "browser.endedDone")
        }
    }

    func testTheScreenShowsOnlyWithTheSwitch() {
        XCTAssertTrue(BrowserAccess.shows(on: ["browser"]))
        XCTAssertFalse(BrowserAccess.shows(on: ["tasks"]))
    }

    func testTheSitesAreRead() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: """
        {"sites": [{"site": "forms.example.com", "level": "submit", "signed_in": true,
          "session_at": "2026-11-02T10:00:00+00:00"}]}
        """)
        let rows = try await api.browserSites()
        XCTAssertEqual(rows.map(\.site), ["forms.example.com"])
        XCTAssertEqual(rows[0].level, BrowserSite.submit)
        XCTAssertTrue(rows[0].signedIn)
        XCTAssertEqual(paths(), ["GET /api/browser/sites"])
    }

    func testSigningOutAndTheStopGoToTheirRoutes() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: """
        {"site": {"site": "forms.example.com", "level": "read", "signed_in": false, "session_at": null},
         "stopped": true}
        """)
        _ = try await api.signOutBrowserSite(site: "forms.example.com")
        let stopped = try await api.setStopped(true)
        XCTAssertTrue(stopped)
        XCTAssertEqual(paths(), ["DELETE /api/browser/sites/forms.example.com/session", "POST /api/stop"])
    }

    func testHisAnswersAboutOtherAddressesAreReadAndForgottenByTheirRoute() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: """
        {"site": {"site": "shop.example.com", "level": "submit", "signed_in": false, "session_at": null,
          "trusted": ["firestore.googleapis.com"], "refused": []}}
        """)
        let saved = try await api.forgetBrowserHost(site: "shop.example.com", host: "cdn.third.org")
        XCTAssertEqual(saved.trusted, ["firestore.googleapis.com"])
        XCTAssertEqual(saved.refused, [])
        XCTAssertEqual(paths(), ["DELETE /api/browser/sites/shop.example.com/hosts/cdn.third.org"])
    }

    func testTheLinksInHerRepliesOpenTheBrowsersScreens() {
        let router = DeepLinkRouter.shared
        XCTAssertTrue(router.handle(URL(string: "sandy://browser/login?url=https%3A%2F%2Fshop.example%2Forders")!))
        // Opened by another app or a page: told apart from her own link (`MainTabView` then opens it
        // only for a site on his list).
        XCTAssertEqual(router.take(), .browserLogin(URL(string: "https://shop.example/orders")!, outside: true))
        router.handle(URL(string: "sandy://browser/login?url=https%3A%2F%2Fshop.example")!, outside: false)
        XCTAssertEqual(router.take(), .browserLogin(URL(string: "https://shop.example")!, outside: false))
        router.handle(URL(string: "sandy://browser/login?url=http%3A%2F%2Fshop.example")!)
        XCTAssertNil(router.take(), "a password never goes in the clear")
        XCTAssertTrue(router.handle(URL(string: "sandy://browser/live?job=j1")!))
        XCTAssertEqual(router.take(), .browserLive("j1"))
        // A sign-in link to anything but a web page opens nothing.
        router.handle(URL(string: "sandy://browser/login?url=file%3A%2F%2F%2Fetc")!)
        XCTAssertNil(router.take())
    }

    func testNoNetworkIsNotTheFillsEnd() {
        XCTAssertFalse(LiveBrowserView.isOver(URLError(.notConnectedToInternet)))
        XCTAssertFalse(LiveBrowserView.isOver(APIError(message: "", status: 503)))
        XCTAssertTrue(LiveBrowserView.isOver(APIError(message: "", status: 404)))
        XCTAssertTrue(LiveBrowserView.isOver(APIError(message: "", status: 409)))
    }

    func testAnAnswerThatDidNotGoSaysSo() async {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let said = await TestClient.make().say("اه", in: "c2", id: "a1b2c3d4e5f60718")
        XCTAssertNil(said)
    }

    func testHerLinksAreTappableInAReply() {
        let shown = Linked.text("سجّل من هون: sandy://browser/login?url=x وبعدين https://example.com")
        let links = shown.runs.compactMap(\.link).map(\.absoluteString)
        XCTAssertEqual(links.sorted(), ["https://example.com", "sandy://browser/login?url=x"])
    }

    /// 13 Nov: the question came while he watched the fill and never showed there. The view reads
    /// the question it waits on, and his answer from it goes into the fill's conversation on the
    /// chat's own path: his line, the turn under that same id, her reply.
    func testTheLiveViewReadsTheQuestionAndAnswersItOnTheChatsPath() async throws {
        let api = TestClient.make()
        StubNetwork.install { request in
            switch request.url?.path ?? "" {
            case "/api/browser/jobs/j1":
                return (200, Data(#"{"id":"j1","site":"httpbin.org","status":"held","open":true,"thread":"c2","#
                    .utf8) + Data(#""ask":{"kind":"confirm","text":"متأكد إنك بدك أبعت؟ (اه/لأ)"}}"#.utf8))
            case "/api/agent/stream":
                return (200, Data("data: {\"reply\":\"انبعت ✅\",\"done\":true}\n\n".utf8))
            default:
                return (200, Data("{}".utf8))
            }
        }
        let job = try await api.browserJob(job: "j1")
        XCTAssertEqual(job.ask, BrowserJobView.Ask(kind: "confirm", text: "متأكد إنك بدك أبعت؟ (اه/لأ)"))
        XCTAssertEqual(job.thread, "c2")
        let said = await api.say("اه", in: "c2", id: "a1b2c3d4e5f60718")
        XCTAssertEqual(said?.reply, "انبعت ✅")
        XCTAssertEqual(paths().suffix(3), ["POST /api/conversations/c2/messages", "POST /api/agent/stream",
                                           "POST /api/conversations/c2/messages"])
        let bodies = StubNetwork.requests.suffix(3).map {
            (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0))) as? [String: Any] ?? [:]
        }
        XCTAssertEqual(bodies[0]["role"] as? String, "user")
        XCTAssertEqual(bodies[1]["conversation_id"] as? String, "c2")
        XCTAssertEqual(bodies[0]["client_msg_id"] as? String, bodies[1]["client_msg_id"] as? String)
        XCTAssertEqual(bodies[2]["text"] as? String, "انبعت ✅")
    }

    func testAnEndedFillShowsWhyItsStepsAndItsLastLook() async throws {
        let api = TestClient.make()
        StubNetwork.install { request in
            switch request.url?.path ?? "" {
            case "/api/browser/jobs/j2":
                return (200, Data(#"{"id":"j2","site":"shop.example","status":"failed","open":false,"thread":"c2","#
                    .utf8) + Data(#""ask":null,"ended":"Stopped: 25 steps","steps":[{"at":"2026-12-15T20:00:00","#
                    .utf8) + Data(#""did":"Pressed «Add to cart»","page":"shop.example/cart"}],"shot":true}"#.utf8))
            case "/api/browser/jobs/j2/shot":
                return (200, Data([0xFF, 0xD8, 0xFF, 0xD9]))
            default:
                return (200, Data("{}".utf8))
            }
        }
        let job = try await api.browserJob(job: "j2")
        XCTAssertFalse(job.open)
        XCTAssertEqual(job.ended, "Stopped: 25 steps")
        XCTAssertEqual(job.steps, [BrowserJobView.Step(at: "2026-12-15T20:00:00", did: "Pressed «Add to cart»",
                                                       page: "shop.example/cart")])
        XCTAssertEqual(job.shot, true)
        let picture = try await api.browserShot(job: "j2")
        XCTAssertEqual(picture, Data([0xFF, 0xD8, 0xFF, 0xD9]))
        XCTAssertEqual(paths().suffix(2), ["GET /api/browser/jobs/j2", "GET /api/browser/jobs/j2/shot"])
    }

    func testAJobFromAnOlderServerStillReads() async throws {
        let api = TestClient.make()
        StubNetwork.install(json: #"{"id":"j3","site":"x.example","status":"held","open":true,"thread":"c","# +
            #""ask":null}"#)
        let job = try await api.browserJob(job: "j3")
        XCTAssertNil(job.ended)
        XCTAssertNil(job.steps)
        XCTAssertNil(job.shot)
    }
}
