import XCTest
@testable import SandyApp

/// The full-screen photo renames or moves a photo: the grid shows its new name and album at
/// once, and an album copy kept on disk before albums and groups were read still opens.
@MainActor
final class PhotoViewerTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testARenamedAndMovedPhotoShowsAtOnce() async throws {
        StubNetwork.install { request in
            if request.url?.path.hasSuffix("/albums") == true {
                return (200, Data(#"{"items":[{"name":"عائلة","count":1}]}"#.utf8))
            }
            return (200, Data((#"{"item":{"id":"p1","name":"العقبة","caption":"","tags":["عائلة","بحر"],"# +
                #""albums":["عائلة"],"groups":[],"created_at":""}}"#).utf8))
        }
        let store = PhotosStore()
        store.photos = [AlbumPhoto(id: "p1", name: "صورة", caption: "", tags: ["سفر", "بحر"],
                                   createdAt: "", albums: ["سفر"])]
        let error = await store.change(api: TestClient.make(), photo: store.photos[0],
                                       name: "العقبة", album: "عائلة")
        XCTAssertNil(error)
        XCTAssertEqual(store.photos[0].name, "العقبة")
        XCTAssertEqual(store.photos[0].albums, ["عائلة"])
        XCTAssertEqual(store.photos[0].smartTags, ["بحر"])
        XCTAssertEqual(store.albums.map(\.name), ["عائلة"])
        let patch = try XCTUnwrap(StubNetwork.requests.first { $0.httpMethod == "PATCH" })
        XCTAssertEqual(patch.url?.path, "/api/photos/p1")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: patch)) as? [String: Any])
        XCTAssertEqual(body["name"] as? String, "العقبة")
        XCTAssertEqual(body["album"] as? String, "عائلة")
    }

    func testAnOldCopyOnDiskStillOpens() throws {
        let old = Data((#"{"id":"p1","name":"n","caption":"","tags":["t"],"# +
            #""createdAt":"2026-12-15T10:00:00+00:00"}"#).utf8)
        let photo = try JSONDecoder().decode(AlbumPhoto.self, from: old)
        XCTAssertEqual(photo.albums, [])
        XCTAssertEqual(photo.groups, [])
        XCTAssertNotNil(photo.added)
    }
}
