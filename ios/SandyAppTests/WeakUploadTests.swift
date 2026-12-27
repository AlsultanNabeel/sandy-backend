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

    func testAFifthPickSaysItWasNotAdded() {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let composer = AttachmentComposer()
        let api = TestClient.make()
        for n in 1...4 { composer.addFile(at: URL(fileURLWithPath: "/tmp/\(n).txt"), api: api) }
        XCTAssertEqual(composer.notice, "")
        composer.addFile(at: URL(fileURLWithPath: "/tmp/5.txt"), api: api)
        XCTAssertEqual(composer.items.count, AttachmentComposer.maxItems)
        XCTAssertEqual(composer.notice, LanguageManager.shared.s("chat.attachFull"))
        composer.clear()
        XCTAssertEqual(composer.notice, "")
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

    /// With the line cut, a photo and a file each say so and hold nothing: they go with the message,
    /// which waits for the internet (`OfflinePhotoTests`). Before, Send stayed off until he took them away.
    func testWithTheLineCutAPickSaysSoAndGoesWithTheMessage() async throws {
        StubNetwork.install { _ in (StubNetwork.offline, Data()) }
        let composer = AttachmentComposer()
        let api = TestClient.make()
        composer.addImage(UIGraphicsImageRenderer(size: CGSize(width: 4, height: 4)).image { _ in }, api: api)
        composer.addFile(at: try file(), api: api)
        for _ in 0..<80 where composer.items.count < 2 { try await Task.sleep(nanoseconds: 25_000_000) }
        try await settled(composer)

        XCTAssertEqual(composer.items.count, 2)
        XCTAssertTrue(composer.items.allSatisfy { $0.error == LanguageManager.shared.s("chat.pickWaits") })
        XCTAssertTrue(composer.ready.isEmpty)
        XCTAssertFalse(composer.holdsSend)
        XCTAssertEqual(composer.outgoing.map(\.isImage), composer.items.map(\.isImage))
        let picks = composer.keepWaiting(api)
        XCTAssertEqual(picks.map(\.id), composer.outgoing.map(\.id))
        XCTAssertTrue(picks.allSatisfy { WaitingPick.bytes($0.id, api) != nil })
        picks.forEach { $0.drop(api) }
    }

    /// One the server refused still holds the send: a message never goes without it in silence.
    func testARefusedPickHoldsTheSendUntilItIsTakenAway() async throws {
        StubNetwork.install(status: 413, json: #"{"error":"too_big","message":"كبير"}"#)
        let composer = AttachmentComposer()
        composer.addFile(at: try file(), api: TestClient.make())
        try await settled(composer)
        XCTAssertEqual(composer.items.first?.error, "كبير")
        XCTAssertTrue(composer.holdsSend)
        XCTAssertTrue(composer.outgoing.isEmpty)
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
