import XCTest
@testable import SandyApp

/// A line written with no internet: back within `ChatStore.sendsItselfWithin` it goes by itself,
/// later it asks first; it outlives the app being closed and is never sent twice.
@MainActor
final class OfflineMessageTests: XCTestCase {
    private static let reply = Data("data: {\"reply\":\"تمام\",\"done\":true}\n\n".utf8)
    private static let ok = Data(#"{"ok":true}"#.utf8)
    private var online = false
    /// The turns that reached the server, by their message id.
    private var reached: [String] = []
    /// Signed in: what waits is kept on disk under its account.
    private static let token = "e30." + Data(#"{"user_id":"offline-test"}"#.utf8).base64EncodedString()
        .replacingOccurrences(of: "=", with: "") + ".sig"

    private func signedIn() -> APIClient {
        let api = TestClient.make()
        api.token = Self.token
        return api
    }

    override func setUp() async throws {
        online = false
        reached = []
        StubNetwork.install { [unowned self] request in
            guard self.online else { return (StubNetwork.offline, Data()) }
            if request.url?.path == "/api/agent/stream" {
                let body = (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: request))) as? [String: Any]
                self.reached.append(body?["client_msg_id"] as? String ?? "")
                return (200, Self.reply)
            }
            if request.url?.path.hasPrefix("/api/conversations/") == true, request.httpMethod == "GET" {
                return (200, Data(#"{"title":"","messages":[]}"#.utf8))
            }
            return (200, Self.ok)
        }
    }

    override func tearDown() async throws {
        StubNetwork.uninstall()
        DiskCache.remove(key: ChatStore.unsentKey, userId: "offline-test")
        ChatStore.keptUnsent = [:]
        await DiskCache.written()
    }

    private var sends: [String] {
        StubNetwork.requests.filter { $0.url?.path == "/api/agent/stream" }.map { request in
            let body = (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: request))) as? [String: Any]
            return body?["client_msg_id"] as? String ?? ""
        }
    }

    private func written(offline store: ChatStore, _ api: APIClient) async throws -> ChatMessage {
        let reply = await store.send(api: api, text: "ذكّرني بالدوا")
        XCTAssertNil(reply)
        let line = try XCTUnwrap(store.messages.first { $0.role == "user" })
        XCTAssertTrue(line.failed)
        XCTAssertNotNil(line.offlineSince, "a line that found no internet waits for it")
        XCTAssertEqual(store.errorMessage, "", "it sends itself: he is not told to send it again")
        return line
    }

    func testBackWithinTenMinutesItSendsItselfUnderItsOwnId() async throws {
        let api = signedIn()
        let store = ChatStore()
        let line = try await written(offline: store, api)
        XCTAssertFalse(store.asksFirst(line), "inside the window it does not ask")

        online = true
        store.now = { Date().addingTimeInterval(ChatStore.sendsItselfWithin - 30) }
        await store.lineIsBack(api: api)

        XCTAssertEqual(store.messages.map(\.text), ["ذكّرني بالدوا", "تمام"])
        XCTAssertFalse(store.messages[0].failed)
        XCTAssertEqual(Set(sends).count, 1, "the same message every time")
        XCTAssertEqual(reached, [line.clientMsgId])
        XCTAssertTrue(ChatStore.unsent(api).isEmpty, "sent, it is no longer waiting")
    }

    func testAfterTenMinutesItAsksBeforeSending() async throws {
        let api = signedIn()
        let store = ChatStore()
        let line = try await written(offline: store, api)
        let tries = sends.count

        online = true
        store.now = { Date().addingTimeInterval(ChatStore.sendsItselfWithin + 30) }
        await store.lineIsBack(api: api)

        XCTAssertEqual(sends.count, tries, "past the window nothing goes without him")
        let waiting = try XCTUnwrap(store.messages.first { $0.id == line.id })
        XCTAssertTrue(store.asksFirst(waiting))
        let reply = await store.retry(api: api, waiting)
        XCTAssertEqual(reply, "تمام", "his yes sends it")
    }

    func testAWaitingLineHeDeletesIsNeverSent() async throws {
        let api = signedIn()
        let store = ChatStore()
        let line = try await written(offline: store, api)

        store.dropWaiting(api, line)
        XCTAssertTrue(store.messages.isEmpty)
        XCTAssertTrue(ChatStore.unsent(api).isEmpty)

        online = true
        await store.lineIsBack(api: api)
        XCTAssertTrue(reached.isEmpty, "a deleted line was sent")
    }

    func testItOutlivesClosingTheAppAndGoesOnce() async throws {
        let api = signedIn()
        let first = ChatStore()
        let line = try await written(offline: first, api)
        let cid = try XCTUnwrap(first.currentID)
        await DiskCache.written()

        // The app was closed: a new run reads what waits from disk, and opens the same
        // conversation, still offline.
        ChatStore.keptUnsent = [:]
        let again = ChatStore()
        await again.open(api: api, id: cid)
        let back = try XCTUnwrap(again.messages.first { $0.clientMsgId == line.clientMsgId })
        XCTAssertTrue(back.failed)
        XCTAssertEqual(back.offlineSince, line.offlineSince, "the window runs from when he wrote it")

        online = true

        async let one: Void = again.lineIsBack(api: api)
        async let two: Void = again.lineIsBack(api: api)
        _ = await (one, two)
        await again.lineIsBack(api: api)

        XCTAssertEqual(reached, [line.clientMsgId], "it reached the server more than once")
        XCTAssertEqual(again.messages.filter { $0.role == "user" }.count, 1)
    }

    func testALineWithAPhotoWaitsAndGoesWithIt() async throws {
        let api = signedIn()
        let photo = ChatAttachment(id: "img1", kind: "image", name: "a.jpg")
        let first = ChatStore()
        _ = await first.send(api: api, text: "شو هاد؟", attachments: [photo])
        let line = try XCTUnwrap(first.messages.first { $0.role == "user" })
        XCTAssertNotNil(line.offlineSince, "a line with a photo waits for the internet too")
        let cid = try XCTUnwrap(first.currentID)
        await DiskCache.written()

        ChatStore.keptUnsent = [:]
        let again = ChatStore()
        await again.open(api: api, id: cid)
        let back = try XCTUnwrap(again.messages.first { $0.clientMsgId == line.clientMsgId })
        XCTAssertEqual(back.attachments, [photo], "the photo is kept with the line")

        online = true
        await again.lineIsBack(api: api)
        let sent = try XCTUnwrap(StubNetwork.requests.last { $0.url?.path == "/api/agent/stream" })
        let body = (try? JSONSerialization.jsonObject(with: StubNetwork.body(of: sent))) as? [String: Any]
        XCTAssertEqual(body?["attachments"] as? [String], ["img1"], "it went without its photo")
        XCTAssertEqual(reached, [line.clientMsgId])
    }

    func testAnAskBarLineWaitsInTheSameOutboxAndGoesInsideTheWindow() async throws {
        let api = signedIn()
        let since = Date()
        ChatStore.keepWaiting(api, cid: ChatStore.askBarCid, clientMsgId: "ask1", text: "ذكّرني", since: since)
        // Tried again and still offline: the window runs from the first time.
        ChatStore.keepWaiting(api, cid: ChatStore.askBarCid, clientMsgId: "ask1", text: "ذكّرني",
                              since: since.addingTimeInterval(60))
        let due = ChatStore.askBarDue(api, now: since.addingTimeInterval(ChatStore.sendsItselfWithin - 30))
        XCTAssertEqual(due.due?.clientMsgId, "ask1")
        XCTAssertEqual(due.due?.since, since)
        XCTAssertTrue(due.expired.isEmpty)

        // A chat conversation never shows it.
        let chat = ChatStore()
        chat.showUnsent(api, cid: "c1")
        XCTAssertTrue(chat.messages.isEmpty)

        ChatStore.forgetUnsent(api, ["ask1"])
        XCTAssertNil(ChatStore.askBarDue(api).due, "answered, it is no longer waiting")
    }

    func testAnAskBarLinePastTheWindowComesBackToTheField() {
        let api = signedIn()
        let since = Date()
        ChatStore.keepWaiting(api, cid: ChatStore.askBarCid, clientMsgId: "ask2", text: "صرفت", since: since)
        let late = ChatStore.askBarDue(api, now: since.addingTimeInterval(ChatStore.sendsItselfWithin + 30))
        XCTAssertNil(late.due, "past the window it does not go by itself")
        XCTAssertEqual(late.expired.map(\.text), ["صرفت"])
        XCTAssertTrue(ChatStore.unsent(api).isEmpty)
    }

    func testWhatHeSeesIsShortInEveryLanguage() {
        for lang in [AppLang.ar, AppLang.en] {
            for key in ["chat.offline.waiting", "chat.offline.ask", "chat.pickWaits", "today.askWaiting"] {
                let text = translate(lang, key)
                XCTAssertFalse(text.isEmpty || text == key, "\(key) has no \(lang) words")
                XCTAssertLessThanOrEqual(text.count, 40, "\(key) in \(lang) is long: \(text)")
            }
        }
    }
}
