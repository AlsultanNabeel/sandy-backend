import XCTest
@testable import SandyApp

/// A photo picked and sent with no internet: the line waits with its bytes on the phone, and once
/// the internet is back the photo goes up first and the line goes with it, once.
@MainActor
final class OfflinePhotoTests: XCTestCase {
    private static let uid = "offline-photo-test"
    private static let token = "e30." + Data(#"{"user_id":"offline-photo-test"}"#.utf8).base64EncodedString()
        .replacingOccurrences(of: "=", with: "") + ".sig"
    private let pick = WaitingPick(id: "PICK-1", name: "photo.jpg", mime: "image/jpeg", isImage: true)
    private let photo = Data("jpeg bytes".utf8)
    /// What the server answers an upload with; `StubNetwork.offline` for no internet at all.
    private var uploads = StubNetwork.offline

    private func signedIn() -> APIClient {
        let api = TestClient.make()
        api.token = Self.token
        return api
    }

    override func setUp() async throws {
        uploads = StubNetwork.offline
        StubNetwork.install { [unowned self] request in
            guard self.uploads != StubNetwork.offline else { return (StubNetwork.offline, Data()) }
            let path = request.url?.path ?? ""
            if path == "/api/attachments" {
                let body = self.uploads == 200 ? #"{"item":{"id":"srv1","kind":"image","name":"photo.jpg"}}"#
                    : #"{"error":"refused","message":"لا"}"#
                return (self.uploads, Data(body.utf8))
            }
            if path == "/api/agent/stream" {
                return (200, Data("data: {\"reply\":\"تمام\",\"done\":true}\n\n".utf8))
            }
            if path.hasPrefix("/api/conversations/"), request.httpMethod == "GET" {
                return (200, Data(#"{"title":"","messages":[]}"#.utf8))
            }
            return (200, Data(#"{"ok":true}"#.utf8))
        }
    }

    override func tearDown() async throws {
        StubNetwork.uninstall()
        pick.drop(signedIn())
        DiskCache.remove(key: ChatStore.unsentKey, userId: Self.uid)
        ChatStore.keptUnsent = [:]
        await DiskCache.written()
    }

    private func sent(_ path: String) -> [[String: Any]] {
        StubNetwork.requests.filter { $0.url?.path == path && $0.httpMethod == "POST" }.map {
            ((try? JSONSerialization.jsonObject(with: StubNetwork.body(of: $0))) as? [String: Any]) ?? [:]
        }
    }

    /// The photo and its words, sent from the field as `ChatView` does.
    private func send(_ store: ChatStore, _ api: APIClient) async throws -> ChatMessage {
        pick.keep(photo, api)
        _ = await store.send(api: api, text: "شو هاد؟", attachments: [pick.shown], picks: [pick])
        return try XCTUnwrap(store.messages.first { $0.role == "user" })
    }

    func testItWaitsThenGoesUpAndTheLineGoesWithIt() async throws {
        let api = signedIn()
        let store = ChatStore()
        let line = try await send(store, api)
        XCTAssertNotNil(line.offlineSince, "it waits for the internet")
        XCTAssertEqual(line.attachments, [pick.shown], "the photo shows in its line meanwhile")
        XCTAssertTrue(sent("/api/agent/stream").isEmpty, "the words never go without the photo")

        uploads = 200
        await store.lineIsBack(api: api)

        XCTAssertEqual(store.messages.map(\.text), ["شو هاد؟", "تمام"])
        XCTAssertEqual(store.messages.first?.attachments.map(\.id), ["srv1"])
        XCTAssertEqual(store.messages.first?.picks, [])
        let up = try XCTUnwrap(sent("/api/attachments").last)
        XCTAssertEqual(up["id"] as? String, pick.id, "the pick's own id each time: kept once")
        XCTAssertEqual(up["data"] as? String, photo.base64EncodedString())
        XCTAssertEqual(sent("/api/agent/stream").map { $0["attachments"] as? [String] }, [["srv1"]])
        XCTAssertTrue(ChatStore.unsent(api).isEmpty)
        await DiskCache.written()                // the file goes in the background
        XCTAssertNil(WaitingPick.bytes(pick.id, api), "its bytes stayed on the phone")
    }

    func testItOutlivesClosingTheApp() async throws {
        let api = signedIn()
        let first = ChatStore()
        let line = try await send(first, api)
        let cid = try XCTUnwrap(first.currentID)
        await DiskCache.written()

        ChatStore.keptUnsent = [:]
        WaitingPick.held = [:]
        uploads = 200
        let again = ChatStore()
        await again.open(api: api, id: cid)

        XCTAssertEqual(sent("/api/attachments").last?["data"] as? String, photo.base64EncodedString())
        XCTAssertEqual(sent("/api/agent/stream").map { $0["client_msg_id"] as? String }, [line.clientMsgId])
        XCTAssertEqual(again.messages.filter { $0.role == "user" }.count, 1)
    }

    /// The day's limit, a busy server: the line is on the phone only, so it is kept and asks.
    func testRefusedForNowItIsKeptAndAsks() async throws {
        let api = signedIn()
        uploads = 429
        let store = ChatStore()
        let line = try await send(store, api)
        XCTAssertTrue(line.failed)
        XCTAssertTrue(store.asksFirst(line), "nothing goes by itself after a refusal")
        XCTAssertEqual(store.errorMessage, "لا")
        XCTAssertEqual(ChatStore.unsent(api).first?.picks, [pick])

        uploads = 200
        await store.lineIsBack(api: api)
        XCTAssertTrue(sent("/api/agent/stream").isEmpty)
        let reply = await store.retry(api: api, line)
        XCTAssertEqual(reply, "تمام", "his tap sends it")
    }

    func testRefusedForGoodItIsNoLongerKept() async throws {
        let api = signedIn()
        uploads = 415
        let line = try await send(ChatStore(), api)
        XCTAssertTrue(line.failed)
        XCTAssertNil(line.offlineSince)
        XCTAssertTrue(ChatStore.unsent(api).isEmpty)
    }

    /// «Stop» while the photo goes up keeps the line, waiting for his tap.
    func testStoppedWhileThePhotoGoesUpItAsks() async throws {
        let api = signedIn()
        uploads = 200
        StubNetwork.delay("POST", by: 1.0)
        let store = ChatStore()
        pick.keep(photo, api)
        let sending = Task {
            await store.send(api: api, text: "شو هاد؟", attachments: [pick.shown], picks: [pick])
        }
        for _ in 0..<40 where sent("/api/attachments").isEmpty { try await Task.sleep(nanoseconds: 25_000_000) }
        store.stop(api: api)
        _ = await sending.value
        let line = try XCTUnwrap(store.messages.first)
        XCTAssertTrue(line.failed)
        XCTAssertTrue(store.asksFirst(line))
        XCTAssertEqual(ChatStore.unsent(api).first?.picks, [pick])
        XCTAssertTrue(sent("/api/agent/stream").isEmpty)
    }

    /// A sign-out spares what waits: the line and the bytes named under it.
    func testASignOutKeepsTheBytesWithTheLine() async throws {
        let api = signedIn()
        _ = try await send(ChatStore(), api)
        DiskCache.clearAll(except: ChatStore.unsentKey)
        await DiskCache.written()
        WaitingPick.held = [:]
        XCTAssertEqual(WaitingPick.bytes(pick.id, api), photo)
    }
}
