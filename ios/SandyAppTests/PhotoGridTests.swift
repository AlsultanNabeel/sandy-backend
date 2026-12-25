import XCTest
@testable import SandyApp

/// The album's grid and viewer: another filter never shows the photos before it, a photo added
/// again is the same one, and only the photos near the open one are kept decoded.
@MainActor
final class PhotoGridTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    private static let page = #"{"items":[{"id":"p1","name":"","caption":"","tags":[],"created_at":""}]}"#

    func testAnotherFilterWithNoNetworkShowsNoneOfThePhotosBeforeIt() async {
        StubNetwork.install(json: Self.page)
        let api = TestClient.make()
        let store = PhotosStore()
        await store.load(api: api)
        XCTAssertEqual(store.photos.map(\.id), ["p1"])
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        store.select(album: "سفر", api: api)
        XCTAssertEqual(store.photos, [])
        await store.load(api: api)
        XCTAssertEqual(store.photos, [])
    }

    func testAnAddTriedAgainCarriesTheSameId() async throws {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let store = PhotosStore()
        let api = TestClient.make()
        for _ in 0..<2 {
            let error = await store.add(api: api, jpeg: Data([1]), name: "", album: "", id: "abcdef0123456789")
            XCTAssertNotNil(error)
        }
        let ids = StubNetwork.requests.filter { $0.httpMethod == "POST" }.map {
            ((try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0))) as? [String: Any])?["id"] as? String
        }
        XCTAssertGreaterThanOrEqual(ids.count, 2)
        XCTAssertEqual(Set(ids), ["abcdef0123456789"])
    }

    func testAPageThatDidNotComeIsOfferedAgain() async {
        StubNetwork.install(json: String(Self.page.dropLast()) + #","next":"c1"}"#)
        let api = TestClient.make()
        let store = PhotosStore()
        await store.load(api: api)
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        await store.loadMore(api: api)
        XCTAssertTrue(store.moreFailed)
        XCTAssertTrue(store.hasMore)
    }

    func testAListReadBeforeADeleteDoesNotBringThePhotoBack() async {
        StubNetwork.install(json: Self.page)
        let api = TestClient.make()
        let store = PhotosStore()
        await store.load(api: api)
        StubNetwork.delay("GET", by: 0.4)
        let reload = Task { await store.load(api: api) }
        try? await Task.sleep(for: .milliseconds(100))
        store.delete(api: api, photo: store.photos[0])
        await reload.value
        XCTAssertEqual(store.photos, [], "the older answer brought back a deleted photo")
    }

    func testOnlyThePhotosBesideTheOpenOneAreKept() {
        let ids = ["a", "b", "c", "d", "e"]
        XCTAssertEqual(PhotoViewer.near("c", in: ids), ["b", "c", "d"])
        XCTAssertEqual(PhotoViewer.near("a", in: ids), ["a", "b"])
        XCTAssertEqual(PhotoViewer.near("e", in: ids), ["d", "e"])
        XCTAssertEqual(PhotoViewer.near("x", in: ids), ["x"])
    }
}
