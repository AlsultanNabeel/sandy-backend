import XCTest
@testable import SandyApp

/// A photo that did not save says so where the user is: inside the add sheet. The message
/// used to go to the album screen underneath the sheet, out of sight.
@MainActor
final class PhotoAddTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testAFailedSaveHandsTheSheetItsMessage() async {
        StubNetwork.install(status: 413, json: #"{"error":"too_big","message":"الصورة كبيرة"}"#)
        let error = await PhotosStore().add(api: TestClient.make(), jpeg: Data([0xFF, 0xD8]),
                                            name: "", album: "")
        XCTAssertEqual(error, "الصورة كبيرة")
    }

    func testASavedPhotoHasNoMessage() async {
        StubNetwork.install(json: #"{"ok": true, "items": []}"#)
        let error = await PhotosStore().add(api: TestClient.make(), jpeg: Data([0xFF, 0xD8]),
                                            name: "", album: "")
        XCTAssertNil(error)
    }

    /// A saved photo is first in the grid and waits to be opened, and a filter for another
    /// album gives way so it can be seen.
    func testANewPhotoIsFirstAndOpens() async {
        StubNetwork.install { request in
            let url = request.url?.absoluteString ?? ""
            if request.httpMethod == "POST" {
                return (200, Data((#"{"ok":true,"id":"new","item":{"id":"new","name":"المؤتمر","caption":"","# +
                    #""tags":["شغل"],"albums":["شغل"],"groups":[],"created_at":""}}"#).utf8))
            }
            if url.contains("/albums") { return (200, Data(#"{"items":[]}"#.utf8)) }
            // The list read before the new photo is in it.
            return (200, Data(#"{"items":[{"id":"old","name":"","caption":"","tags":[],"created_at":""}]}"#.utf8))
        }
        let store = PhotosStore()
        store.selectedAlbum = "سفر"
        let error = await store.add(api: TestClient.make(), jpeg: Data([0xFF, 0xD8]),
                                    name: "المؤتمر", album: "شغل")
        XCTAssertNil(error)
        XCTAssertNil(store.selectedAlbum)
        XCTAssertEqual(store.photos.map(\.id), ["new", "old"])
        XCTAssertEqual(store.justAdded?.id, "new")
    }
}
