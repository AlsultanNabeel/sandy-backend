import UIKit
import XCTest
@testable import SandyApp

/// A photo or a file sent on a weak line: it ends in a clear state, is never lost in silence,
/// and going up again under the same pick is one attachment, not two.
@MainActor
final class WeakUploadTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func settled(_ composer: AttachmentComposer) async throws {
        for _ in 0..<80 where composer.items.contains(where: { $0.uploaded == nil && $0.error == nil }) {
            try await Task.sleep(nanoseconds: 25_000_000)
        }
    }

    private func file() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("notes.pdf")
        try Data("pdf".utf8).write(to: url)
        return url
    }

    /// With the line cut, a photo and a file each say so, and the message waits for them
    /// (taken away or sent again): before, the text went alone and the picks were dropped.
    func testWithTheLineCutAPickSaysSoAndHoldsTheSend() async throws {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let composer = AttachmentComposer()
        let api = TestClient.make()
        composer.addImage(UIGraphicsImageRenderer(size: CGSize(width: 4, height: 4)).image { _ in }, api: api)
        composer.addFile(at: try file(), api: api)
        for _ in 0..<80 where composer.items.count < 2 { try await Task.sleep(nanoseconds: 25_000_000) }
        try await settled(composer)

        XCTAssertEqual(composer.items.count, 2)
        XCTAssertTrue(composer.items.allSatisfy { $0.error == LanguageManager.shared.s("chat.uploadFailed") })
        XCTAssertTrue(composer.ready.isEmpty)
        XCTAssertTrue(composer.holdsSend, "a pick that did not go up is never sent without, in silence")
        composer.remove(composer.items[0].id)
        composer.remove(composer.items[0].id)
        XCTAssertFalse(composer.holdsSend)
    }

    /// A slow line: the upload is still going, the send waits, and it ends uploaded once.
    func testOnASlowLineThePickEndsUploadedOnce() async throws {
        StubNetwork.install { _ in
            (200, Data(#"{"item":{"id":"a1","kind":"file","name":"notes.pdf"}}"#.utf8))
        }
        StubNetwork.delay("POST", by: 0.4)
        let composer = AttachmentComposer()
        composer.addFile(at: try file(), api: TestClient.make())
        for _ in 0..<40 where StubNetwork.requests.isEmpty { try await Task.sleep(nanoseconds: 25_000_000) }
        XCTAssertTrue(composer.holdsSend, "still going up")
        try await settled(composer)
        XCTAssertEqual(composer.ready.map(\.id), ["a1"])
        XCTAssertFalse(composer.holdsSend)
        XCTAssertEqual(StubNetwork.requests.filter { $0.url?.path == "/api/attachments" }.count, 1)
    }
}
