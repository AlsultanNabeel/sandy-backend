import XCTest
@testable import SandyApp

/// His arrangement of a page is his work: one made with no network waits and goes later, and
/// one made while the layout changed elsewhere is asked about.
@MainActor
final class LayoutStoreTests: XCTestCase {
    private lazy var api: APIClient = {
        let api = TestClient.make()
        api.token = SessionTests.token("layout-\(UUID().uuidString.prefix(8))")
        return api
    }()
    private let store = LayoutStore.shared

    override func setUp() async throws { store.reset() }

    override func tearDown() async throws {
        store.reset()
        StubNetwork.uninstall()
    }

    private func server(_ doc: LayoutDocument) -> Data { (try? JSONEncoder().encode(doc)) ?? Data() }

    private func arranged(_ rev: Int = 0) throws -> LayoutDocument {
        var doc = store.doc
        let page = try XCTUnwrap(doc.page("today"))
        try doc.remove(try XCTUnwrap(page.components.last?.id))
        doc.rev = rev
        return doc
    }

    private func puts() -> Int { StubNetwork.requests.filter { $0.httpMethod == "PUT" }.count }

    private func waitFor(_ check: () -> Bool) async {
        for _ in 0..<100 where !check() { try? await Task.sleep(for: .milliseconds(50)) }
    }

    /// I3-07: reopened, the app read the old layout from the server over his.
    func testAnArrangementMadeOfflineIsSentWhenTheAppOpensAgain() async throws {
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        let mine = try arranged()
        store.commit(mine, api: api)
        await waitFor { puts() > 0 }
        try? await Task.sleep(for: .milliseconds(2500))   // its tries end
        await DiskCache.written()
        store.reset()   // the app opens again

        var kept = mine
        kept.rev = 5
        let old = server(.initial), new = server(kept)
        StubNetwork.install { req in (200, req.httpMethod == "PUT" ? new : old) }
        await store.load(api: api)
        XCTAssertEqual(puts(), 1, "his arrangement was never sent")
        XCTAssertEqual(store.doc.page("today"), mine.page("today"))
        XCTAssertEqual(store.doc.rev, 5)
        await DiskCache.written()
        store.reset()
        await store.load(api: api)
        XCTAssertEqual(puts(), 1, "sent once")
    }

    /// I3-08: Done threw the whole session away when talk had changed a page meanwhile.
    func testAChangeMeanwhileIsAskedAbout() async throws {
        StubNetwork.install(json: "{}")
        let editor = PageEditor(pageID: "today")
        editor.begin()
        editor.done(api: api)
        XCTAssertFalse(editor.isEditing)
        try? await Task.sleep(for: .milliseconds(600))
        XCTAssertEqual(puts(), 0, "nothing changed, nothing sent")

        editor.begin()
        editor.remove(try XCTUnwrap(editor.page?.components.first?.id))
        let elsewhere = server(try arranged(7))
        StubNetwork.install { _ in (200, elsewhere) }
        await store.load(api: api)
        editor.done(api: api)
        XCTAssertTrue(editor.changedMeanwhile)
        XCTAssertTrue(editor.isEditing, "his arrangement was dropped")
        let mine = editor.page
        editor.keepMine(api: api)
        XCTAssertEqual(store.doc.page("today"), mine)
        XCTAssertEqual(store.doc.rev, 7)
        await waitFor { puts() > 0 }
    }
}
