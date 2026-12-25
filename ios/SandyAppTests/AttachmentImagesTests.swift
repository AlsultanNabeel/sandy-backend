import XCTest
@testable import SandyApp

/// Attachments are deleted thirty days after they are saved: an old chat must say the image
/// expired, not sit on a loading placeholder for ever.
@MainActor
final class AttachmentImagesTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testAnAttachmentTheServerNoLongerHasReadsAsExpired() async {
        StubNetwork.install(status: 404, json: #"{"error": "not_found"}"#)
        let result = await AttachmentImages().load("gone-\(UUID().uuidString)", api: TestClient.make())
        XCTAssertEqual(result, .expired)
    }

    func testAnOutageIsNotAnExpiredImage() async {
        StubNetwork.install(status: 503, json: #"{"error": "down"}"#)
        let result = await AttachmentImages().load("x-\(UUID().uuidString)", api: TestClient.make())
        XCTAssertEqual(result, .failed)
    }

    /// Final audit: a picture kept in the album, then changed by his words and kept again, went
    /// under the first one's id, so the server kept only the first and the app said it was saved.
    func testAChangedPictureIsKeptAsItsOwnPhoto() {
        var album = AlbumKeep()
        let first = album.id
        album.saved(first)
        XCTAssertTrue(album.kept)
        album = AlbumKeep()
        XCTAssertNotEqual(album.id, first)
        album.saved(first)
        XCTAssertFalse(album.kept, "the answer was about the picture before")
    }

    /// A bubble drew the whole photo, decoded as it came on screen.
    func testABubbleDrawsASmallCopyOfTheSameShape() async {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let whole = UIGraphicsImageRenderer(size: CGSize(width: 1600, height: 1200), format: format).image { _ in }
        let images = AttachmentImages()
        let small = await images.bubble("a", whole)
        XCTAssertEqual(small.size.height * small.scale, AttachmentImages.bubblePixels, accuracy: 1)
        XCTAssertEqual(small.size.width * small.scale, AttachmentImages.bubblePixels * 4 / 3, accuracy: 1)
        let again = await images.bubble("a", whole)
        XCTAssertTrue(again === small, "made once")
    }
}
