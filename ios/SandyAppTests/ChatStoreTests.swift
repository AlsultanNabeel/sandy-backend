import XCTest
@testable import SandyApp

/// The chat store's sends (audit batch 11).
@MainActor
final class ChatStoreTests: XCTestCase {
    /// I2-10: a rename or a delete with no network was undone later with no word.
    func testARenameThatDidNotGoIsPutBackAndSaid() async {
        let store = ChatStore()
        store.conversations = [ConversationMeta(id: "c1", title: "قديم", updatedAt: "")]
        StubNetwork.install(status: 500, json: "{}")
        await store.rename(api: TestClient.make(), id: "c1", title: "جديد")
        XCTAssertEqual(store.conversations.first?.title, "قديم")
        XCTAssertNotNil(NoticeCenter.shared.notice)
        NoticeCenter.shared.drop()
        await store.delete(api: TestClient.make(), id: "c1")
        XCTAssertTrue(store.conversations.isEmpty)
        await UndoCenter.shared.commitBeforeSignOut()
        for _ in 0..<60 where store.conversations.isEmpty { try? await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(store.conversations.map(\.id), ["c1"])
        XCTAssertNotNil(NoticeCenter.shared.notice)
        NoticeCenter.shared.drop()
    }

    /// B3-09: chats past the newest two hundred were reachable by search only.
    func testTheEndOfTheHistoryBringsTheOlderOnesOnce() async {
        let store = ChatStore()
        store.conversations = (0..<ChatStore.listPage).map {
            ConversationMeta(id: "c\($0)", title: "", updatedAt: "2026-12-01T10:00:00+00:00")
        }
        StubNetwork.install(status: 200, json: #"{"items":[{"id":"c199","title":"","# +
            #""updated_at":"2026-12-01T10:00:00+00:00"},{"id":"old","title":"","# +
            #""updated_at":"2026-11-01T10:00:00+00:00"}]}"#)
        await store.loadOlder(api: TestClient.make(), after: "c5")          // not the last row
        XCTAssertTrue(StubNetwork.requests.isEmpty)
        await store.loadOlder(api: TestClient.make(), after: "c199")
        XCTAssertEqual(store.conversations.count, ChatStore.listPage + 1)
        XCTAssertEqual(store.conversations.last?.id, "old")
        XCTAssertEqual(StubNetwork.requests.last?.url?.query, "before=2026-12-01T10:00:00%2B00:00")
        store.conversations = [ConversationMeta(id: "one", title: "", updatedAt: "")]
        let asked = StubNetwork.requests.count
        await store.loadOlder(api: TestClient.make(), after: "one")         // nothing before it
        XCTAssertEqual(StubNetwork.requests.count, asked)
    }

    override func tearDown() {
        StubNetwork.uninstall()
        // The store keeps the open conversation per account; the tests have none.
        UserDefaults.standard.removeObject(forKey: "sandy_current_conv.")
    }

    private static let reply = Data("data: {\"reply\":\"تمام\",\"done\":true}\n\n".utf8)

    private func field(_ request: URLRequest, _ key: String) -> String? {
        let json = try? JSONSerialization.jsonObject(with: StubNetwork.body(of: request)) as? [String: Any]
        return json?[key] as? String
    }

    private func sent(_ path: String) -> [URLRequest] {
        StubNetwork.requests.filter { $0.url?.path.hasSuffix(path) == true }
    }

    /// The conversation list the store reloads after saving a reply.
    private var listReloads: Int {
        StubNetwork.requests.filter { $0.httpMethod == "GET" && $0.url?.path == "/api/conversations" }.count
    }

    /// The store saves lines in the background; wait for them so none reaches the next test.
    private func settle(until done: () -> Bool) async {
        for _ in 0..<40 where !done() { try? await Task.sleep(nanoseconds: 50_000_000) }
    }

    /// F13 + M10: «أعد المحاولة» sent the line under a new id, so a turn the server had run
    /// (its reply lost on the way) ran again, and the line was added to the conversation twice.
    func testRetrySendsTheFailedLineAgainUnderItsOwnId() async throws {
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Data(#"{"ok":true}"#.utf8)) }
            let tries = StubNetwork.requests.filter { $0.url?.path == "/api/agent/stream" }.count
            return tries == 1 ? (500, Data(#"{"error":"internal_error"}"#.utf8)) : (200, Self.reply)
        }
        let api = TestClient.make()
        let store = ChatStore()
        let first = await store.send(api: api, text: "ذكريني بالدوا")
        XCTAssertNil(first)
        let failed = try XCTUnwrap(store.messages.first { $0.failed })

        let reply = await store.retry(api: api, failed)
        XCTAssertEqual(reply, "تمام")
        await settle { sent("/messages").count >= 3 && listReloads >= 1 }   // the line twice, the reply once

        XCTAssertEqual(store.messages.map(\.role), ["user", "sandy"])
        XCTAssertFalse(store.messages[0].failed)
        let sends = sent("/api/agent/stream").map { field($0, "client_msg_id") }
        XCTAssertEqual(sends.count, 2)
        XCTAssertEqual(sends[0], sends[1], "the retry went as another message")
        let lines = sent("/messages").filter { field($0, "role") == "user" }.map { field($0, "client_msg_id") }
        XCTAssertEqual(lines, [sends[0], sends[0]], "the line was saved again under another id")
    }

    /// M2: the streaming bubble's id was kept from the reply before, so «stop» before the first
    /// word of the next one sent that whole earlier reply as what was shown, and saved it again.
    func testStoppingBeforeTheFirstWordKeepsNothingOfTheReplyBefore() async {
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Data(#"{"ok":true}"#.utf8)) }
            return (200, Data("data: {\"text\":\"أ\"}\n\ndata: {\"reply\":\"أ\",\"done\":true}\n\n".utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        _ = await store.send(api: api, text: "أول")
        await settle { sent("/messages").count >= 2 && listReloads >= 1 }

        StubNetwork.delay("POST", by: 1.0)                  // the next reply has not begun
        let second = Task { await store.send(api: api, text: "تاني") }
        try? await Task.sleep(nanoseconds: 200_000_000)
        store.stop(api: api)
        _ = await second.value
        await settle { !sent("/stop").isEmpty }

        XCTAssertEqual(sent("/stop").first.flatMap { field($0, "partial") }, "",
                       "the reply before was sent as what was shown")
        XCTAssertEqual(store.messages.map(\.text), ["أول", "أ", "تاني"])
        try? await Task.sleep(nanoseconds: 1_200_000_000)   // past the stop's answer
        XCTAssertEqual(sent("/messages").filter { field($0, "role") == "sandy" }.count, 1,
                       "the reply before was saved a second time")
    }

    /// M4: opening another conversation or a new one while a reply streamed cancelled it with
    /// nothing saved, so the question was left with no answer.
    func testLeavingWhileAReplyStreamsKeepsWhatArrived() async {
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Data(#"{"ok":true}"#.utf8)) }
            return (200, Data(("data: {\"text\":\"نص الرد\"}\n\n"
                               + "data: {\"reply\":\"نص الرد كامل\",\"done\":true}\n\n").utf8))
        }
        StubNetwork.pause("/api/agent/stream", after: "\n\n", by: 1.0)
        let api = TestClient.make()
        let store = ChatStore()
        let sending = Task { await store.send(api: api, text: "سؤال طويل") }
        await settle { store.messages.count == 2 }           // her first words are showing
        XCTAssertEqual(store.messages.last?.text, "نص الرد")

        store.startNew(api: api)
        _ = await sending.value
        await settle { sent("/messages").count >= 2 && !sent("/stop").isEmpty }

        XCTAssertTrue(store.messages.isEmpty)
        let kept = sent("/messages").filter { field($0, "role") == "sandy" }.map { field($0, "text") }
        XCTAssertEqual(kept, ["نص الرد"], "what arrived was not kept in the conversation left")
        XCTAssertEqual(sent("/stop").first.flatMap { field($0, "partial") }, "نص الرد")
        try? await Task.sleep(nanoseconds: 1_000_000_000)   // past the rest of the stream
    }

    /// M5: «edit» stayed on after another conversation or a new one was opened, so the next
    /// send there dropped that conversation's last line and its reply.
    func testOpeningAnotherConversationEndsTheEdit() async {
        StubNetwork.install(json: #"{"id":"c2","title":"","messages":[{"role":"user","text":"قديم"}]}"#)
        let api = TestClient.make()
        let store = ChatStore()
        store.editingLast = true
        await store.open(api: api, id: "c2")
        XCTAssertFalse(store.editingLast, "the edit went along to another conversation")
        store.editingLast = true
        store.startNew(api: api)
        XCTAssertFalse(store.editingLast, "the edit went along to a new conversation")
    }

    /// 12 Nov: a fill's question was written while the chat was open and never showed. While a
    /// fill asked from this conversation is open, and once more as it closes, the store fetches
    /// what Sandy wrote there on her own; a fill of another conversation fetches nothing.
    func testWhatAFillWritesOnItsOwnShowsWhileTheChatIsOpen() async {
        var open = true
        var said = [#"{"role":"user","text":"عبّيلي"}"#,
                    #"{"role":"sandy","text":"عم عبّي","live":{"job":"j1"}}"#]
        StubNetwork.install { request in
            let path = request.url?.path ?? ""
            if path == "/api/browser/jobs" {
                let jobs = open ? #"[{"id":"j1","site":"httpbin.org","status":"held","thread":"c2"},"#
                    + #"{"id":"j2","site":"x.org","status":"running","thread":"c9"}]"# : "[]"
                return (200, Data(#"{"jobs":\#(jobs)}"#.utf8))
            }
            return (200, Data(#"{"id":"c2","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c2")
        said.append(#"{"role":"sandy","text":"متأكد إنك بدك أبعت؟ (اه/لأ)"}"#)
        await store.followFills(api: api)
        XCTAssertEqual(store.messages.last?.text, "متأكد إنك بدك أبعت؟ (اه/لأ)")
        open = false
        said.append(#"{"role":"sandy","text":"لغيت التعبئة"}"#)
        await store.followFills(api: api)
        XCTAssertEqual(store.messages.last?.text, "لغيت التعبئة", "its last word as it closed")
        said.append(#"{"role":"sandy","text":"بعدها"}"#)
        await store.followFills(api: api)
        XCTAssertEqual(store.messages.count, 4, "no fill open here: nothing fetched")
        XCTAssertFalse(store.followingFill, "closed: the chat stops looking")
    }

    /// 16 Dec: a search in the background ended while the chat was open and its hotels never
    /// showed. Its end took its progress line's place, so the count stayed the same, and the look
    /// that saw it closed came before its end was written. Both show now.
    func testASearchsEndShowsInPlaceOfItsProgressLine() async {
        var open = true
        var said = [#"{"role":"user","text":"لاقيلي فندق"}"#,
                    #"{"role":"sandy","text":"بلّشت دوّر","live":{"job":"j1"}}"#,
                    #"{"role":"sandy","text":"⏳ لسا بدوّر على booking.com."}"#]
        StubNetwork.install { request in
            if request.url?.path == "/api/browser/jobs" {
                let jobs = open ? #"[{"id":"j1","site":"booking.com","status":"running","thread":"c6"}]"# : "[]"
                return (200, Data(#"{"jobs":\#(jobs)}"#.utf8))
            }
            return (200, Data(#"{"id":"c6","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c6")
        await store.followFills(api: api)
        XCTAssertTrue(store.followingFill)
        open = false
        await store.followFills(api: api)
        XCTAssertTrue(store.followingFill, "closed with nothing new yet: one more look")
        said[2] = #"{"role":"sandy","text":"هاد اللي لقيته على booking.com"}"#
        await store.followFills(api: api)
        XCTAssertEqual(store.messages.map(\.text), ["لاقيلي فندق", "بلّشت دوّر", "هاد اللي لقيته على booking.com"])
        XCTAssertFalse(store.followingFill)
    }

    /// 11 Dec: pulling the chat to refresh jittered. A refresh rebuilt every row under new ids,
    /// so each one was taken out and put back; the rows already shown keep theirs.
    func testARefreshKeepsTheRowsAlreadyShown() async {
        var said = [#"{"role":"user","text":"مرحبا"}"#, #"{"role":"sandy","text":"أهلين"}"#]
        StubNetwork.install { _ in
            (200, Data(#"{"id":"c4","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c4")
        let before = store.messages.map(\.id)
        said.append(#"{"role":"sandy","text":"خلصت الشغلة"}"#)
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.map(\.text), ["مرحبا", "أهلين", "خلصت الشغلة"])
        XCTAssertEqual(Array(store.messages.map(\.id).prefix(2)), before, "the rows shown were rebuilt")
    }

    /// A long thread comes a page at a time: the page before goes above, what is new still shows
    /// at the end, and what was loaded above stays.
    func testOlderLinesGoAboveAndARefreshKeepsThem() async {
        func line(_ n: Int) -> String { #"{"seq":\#(n),"role":"user","text":"سطر \#(n)"}"# }
        var newest = [3, 4]
        StubNetwork.install { request in
            let older = request.url?.query?.contains("before=") == true
            let lines = (older ? [1, 2] : newest).map(line).joined(separator: ",")
            return (200, Data(#"{"title":"","messages":[\#(lines)]\#(older ? "" : #","next":3"#)}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c7")
        XCTAssertEqual(store.olderFrom, 3)
        await store.loadOlderLines(api: api)
        XCTAssertEqual(StubNetwork.requests.last?.url?.query, "limit=100&before=3")
        XCTAssertNil(store.olderFrom, "the thread's start: nothing before it")
        XCTAssertEqual(store.messages.map(\.seq), [1, 2, 3, 4])
        newest = [4, 5]
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.map(\.seq), [1, 2, 3, 4, 5])
    }

    /// Lines said since the chat was opened have no number: the server's page is found among them
    /// by its first two lines.
    func testThePageIsFoundAmongLinesWithNoNumber() {
        func said(_ words: [String], from seq: Int? = nil) -> [ChatMessage] {
            words.enumerated().map { place, text in
                var line = ChatMessage(role: "user", text: text)
                line.seq = seq.map { $0 + place }
                return line
            }
        }
        let shown = said(["a", "b", "b", "c", "d"])
        XCTAssertEqual(ChatStore.olderThan(said(["b", "c", "d"], from: 3), more: true, in: shown), 2)
        XCTAssertEqual(ChatStore.olderThan(said(["b", "c", "d"], from: 3), more: false, in: shown), 0)
        XCTAssertEqual(ChatStore.olderThan(said(["x", "y"], from: 9), more: true, in: shown), 0)
    }

    /// 14 Dec: background work's result landed at the bottom, lost among the lines said since. It
    /// is put under the reply that started the job, where its card is, and the card stays.
    func testAJobsResultLandsUnderItsCard() async {
        var said = [#"{"role":"user","text":"قارني"}"#, #"{"role":"sandy","text":"بشتغل عليها"}"#,
                    #"{"role":"user","text":"وكمان؟"}"#, #"{"role":"sandy","text":"أكيد"}"#]
        StubNetwork.install { _ in
            (200, Data(#"{"id":"c5","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c5")
        store.messages[1].job = "j1"
        said.append(#"{"role":"sandy","text":"خلصت: النتيجة"}"#)
        await store.refresh(api: api, endedJob: "j1")
        XCTAssertEqual(store.messages.map(\.text), ["قارني", "بشتغل عليها", "خلصت: النتيجة", "وكمان؟", "أكيد"])
        XCTAssertEqual(store.messages[1].job, "j1")
    }

    /// 8 Dec: the app asked for his fills every five seconds with none open. A conversation where
    /// no fill was ever started asks nothing; a reply that starts one is followed at once.
    func testAConversationWithNoFillNeverAsksForFills() async {
        StubNetwork.install(json: #"{"id":"c3","title":"","messages":[{"role":"user","text":"مرحبا"}]}"#)
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c3")
        await store.followFills(api: api)
        await store.followFills(api: api)
        XCTAssertFalse(StubNetwork.requests.contains { $0.url?.path == "/api/browser/jobs" })
        XCTAssertFalse(store.followingFill)
    }

    // MARK: - December audit (I2-01, I2-02, I2-03, I2-06, I1-14)

    private static let ok = Data(#"{"ok":true}"#.utf8)

    /// I2-01: editing a line that never got there took back the exchange before it. The rewind
    /// names its line, so the server drops nothing when its last line is another.
    func testARewindNamesTheLineItIsAbout() async throws {
        StubNetwork.install { request in
            request.url?.path == "/api/agent/stream" ? (200, Self.reply) : (200, Self.ok)
        }
        let api = TestClient.make()
        let store = ChatStore()
        _ = await store.send(api: api, text: "ضيف حليب")
        let line = try XCTUnwrap(store.messages.first?.clientMsgId)
        _ = await store.regenerate(api: api)
        XCTAssertEqual(sent("/rewind").first.flatMap { field($0, "client_msg_id") }, line)
        _ = await store.editLast(api: api, to: "ضيف خبز")
        XCTAssertEqual(sent("/rewind").last.flatMap { field($0, "client_msg_id") }, line,
                       "answered again, the line keeps its id")
        await settle { sent("/messages").count >= 5 && listReloads >= 3 }
        let replies = sent("/messages").filter { field($0, "role") == "sandy" }.map { field($0, "client_msg_id") }
        XCTAssertEqual(Set(replies), Set(sent("/api/agent/stream").map { field($0, "client_msg_id") }),
                       "a reply goes under its send's id, so the server keeps it once")
    }

    /// Final audit: a photo picked while editing the last line was dropped with nothing said.
    func testAPhotoPickedWhileEditingGoesWithTheLine() async {
        StubNetwork.install { request in
            request.url?.path == "/api/agent/stream" ? (200, Self.reply) : (200, Self.ok)
        }
        let api = TestClient.make()
        let store = ChatStore()
        func file(_ id: String) -> ChatAttachment { ChatAttachment(id: id, kind: "image", name: id) }
        _ = await store.send(api: api, text: "شو هاد؟", attachments: [file("a")])
        _ = await store.editLast(api: api, to: "وهاد؟", adding: [file("b")])
        XCTAssertEqual(store.messages.first?.attachments.map(\.id), ["a", "b"])
        _ = await store.editLast(api: api, to: "وهدول؟", adding: ["c", "d", "e"].map(file))
        XCTAssertEqual(store.messages.first?.attachments.map(\.id), ["a", "c", "d", "e"])
        await settle { sent("/messages").count >= 6 && listReloads >= 3 }
    }

    /// A line from the history is named too: its id comes with it.
    func testALineFromTheHistoryKeepsItsId() async {
        StubNetwork.install(json: #"{"id":"c7","title":"","messages":[{"role":"user","text":"قديم","# +
            #""client_msg_id":"abc"}]}"#)
        let store = ChatStore()
        await store.open(api: TestClient.make(), id: "c7")
        XCTAssertEqual(store.messages.first?.clientMsgId, "abc")
    }

    /// I2-02: a conversation still loading took the place of the one he had begun to write.
    func testAConversationThatLoadsLateDoesNotReplaceWhatHeSent() async {
        StubNetwork.install { request in
            if request.httpMethod == "GET" {
                return (200, Data(#"{"id":"old","title":"","messages":[{"role":"user","text":"قديم"}]}"#.utf8))
            }
            return request.url?.path == "/api/agent/stream" ? (200, Self.reply) : (200, Self.ok)
        }
        StubNetwork.delay("GET", by: 0.6)
        let api = TestClient.make()
        let store = ChatStore()
        let opening = Task { await store.open(api: api, id: "old") }
        try? await Task.sleep(nanoseconds: 100_000_000)
        _ = await store.send(api: api, text: "جديد")
        await opening.value
        XCTAssertEqual(store.messages.map(\.text), ["جديد", "تمام"])
        XCTAssertNotEqual(store.currentID, "old")
        await settle { listReloads >= 1 }
    }

    /// I2-03: a reply cut for good was shown and saved as if it were whole.
    func testAReplyCutForGoodSaysSoAndIsNotSavedAsWhole() async throws {
        var whole = false
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Self.ok) }
            return (200, whole ? Data("data: {\"reply\":\"نص الرد كامل\",\"done\":true}\n\n".utf8)
                               : Data("data: {\"text\":\"نص\"}\n\n".utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        let reply = await store.send(api: api, text: "سؤال")
        XCTAssertNil(reply, "half a reply is not read aloud")
        XCTAssertEqual(store.messages.map(\.text), ["سؤال", "نص"])
        XCTAssertTrue(store.messages[1].cut)
        XCTAssertEqual(store.errorMessage, L10nErrors.s("replyCut"))
        XCTAssertTrue(sent("/messages").allSatisfy { field($0, "role") == "user" })

        whole = true
        _ = await store.retry(api: api, store.messages[0])
        XCTAssertEqual(store.messages.map(\.text), ["سؤال", "نص الرد كامل"])
        XCTAssertEqual(Set(sent("/api/agent/stream").map { field($0, "client_msg_id") }).count, 1,
                       "the same message: the server hands back the reply it has")
        await settle { sent("/messages").count >= 3 && listReloads >= 1 }
    }

    /// I2-06: «أعد المحاولة» on an old line stopped the reply that was coming.
    func testRetryWaitsForTheReplyThatIsComing() async throws {
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Self.ok) }
            let first = StubNetwork.requests.filter { $0.url?.path == "/api/agent/stream" }.count == 1
            return first ? (500, Data(#"{"error":"internal_error"}"#.utf8)) : (200, Self.reply)
        }
        let api = TestClient.make()
        let store = ChatStore()
        _ = await store.send(api: api, text: "أول")
        let failed = try XCTUnwrap(store.messages.first)
        StubNetwork.delay("POST", by: 0.5)
        let second = Task { await store.send(api: api, text: "تاني") }
        try? await Task.sleep(nanoseconds: 150_000_000)
        let again = await store.retry(api: api, failed)
        XCTAssertNil(again)
        let reply = await second.value
        XCTAssertEqual(reply, "تمام")
        await settle { listReloads >= 1 }
    }

    /// I1-14: today's limit read as «try again», for the rest of the day.
    func testWhatTheServerRefusedIsSaid() async {
        StubNetwork.install { request in
            request.url?.path == "/api/agent/stream"
                ? (429, Data(#"{"error":"quota","message":"خلصت رسائل اليوم."}"#.utf8)) : (200, Self.ok)
        }
        let store = ChatStore()
        _ = await store.send(api: TestClient.make(), text: "مرحبا")
        XCTAssertEqual(store.errorMessage, "خلصت رسائل اليوم.")
    }

    /// A line answered again that failed goes again as that answer, not as the one taken back.
    func testRetryAfterAFailedRewriteAsksForTheNewAnswer() async throws {
        StubNetwork.install { request in
            guard request.url?.path == "/api/agent/stream" else { return (200, Self.ok) }
            let n = StubNetwork.requests.filter { $0.url?.path == "/api/agent/stream" }.count
            return n == 2 ? (500, Data(#"{"error":"internal_error"}"#.utf8)) : (200, Self.reply)
        }
        let api = TestClient.make()
        let store = ChatStore()
        _ = await store.send(api: api, text: "سؤال")
        _ = await store.regenerate(api: api)
        _ = await store.retry(api: api, try XCTUnwrap(store.messages.first))
        let ids = sent("/api/agent/stream").map { field($0, "client_msg_id") }
        XCTAssertEqual(ids.count, 3)
        XCTAssertNotEqual(ids[0], ids[1])
        XCTAssertEqual(ids[1], ids[2])
        await settle { listReloads >= 2 }
    }

    /// I2-09: three hundred chunks were three hundred readings of the whole reply.
    func testQuickChunksAreShownAFewTimesAndTheLastOneIs() async throws {
        var shown: [String] = []
        let pacer = ChunkPacer { shown.append($0) }
        for n in 1...300 { pacer.take("\(n)") }
        XCTAssertEqual(shown, ["1"])
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(shown, ["1", "300"])
        pacer.take("301")
        pacer.take("302")
        pacer.stop()
        try await Task.sleep(nanoseconds: 150_000_000)
        XCTAssertEqual(shown, ["1", "300", "301"])
    }

    /// I2-11: a file that cannot be read did nothing at all.
    func testAFileThatCannotBeReadSaysSo() async throws {
        let composer = AttachmentComposer()
        composer.addFile(at: URL(fileURLWithPath: "/no/such/file.pdf"), api: TestClient.make())
        XCTAssertEqual(composer.items.map(\.name), ["file.pdf"])
        for _ in 0..<40 where composer.items.first?.error == nil { try await Task.sleep(nanoseconds: 25_000_000) }
        XCTAssertEqual(composer.items.first?.error, LanguageManager.shared.s("chat.fileUnreadable"))
    }

    /// Final audit: the list reloaded while «تراجع» was still offered brought the deleted
    /// conversation back.
    func testAConversationDeletedStaysGoneWhileUndoIsOffered() async {
        defer { UndoCenter.shared.drop() }
        StubNetwork.install(json: #"{"items":[{"id":"c1","title":"أ","updated_at":""},"# +
            #"{"id":"c2","title":"ب","updated_at":""}]}"#)
        let api = TestClient.make()
        let store = ChatStore()
        await store.loadList(api: api)
        XCTAssertEqual(store.conversations.map(\.id), ["c1", "c2"])
        await store.delete(api: api, id: "c1")
        await store.loadList(api: api)
        XCTAssertEqual(store.conversations.map(\.id), ["c2"], "the reload brought back a deleted conversation")
        UndoCenter.shared.undo()
        XCTAssertEqual(store.conversations.map(\.id), ["c1", "c2"])
    }

    /// Final audit: a refresh (a search's result landing) took «أعد المحاولة» off a line that did
    /// not go, and dropped one the server never had. One whose reply is there is not failed.
    func testARefreshKeepsWhatDidNotGo() async {
        var said = [#"{"role":"user","text":"مرحبا","client_msg_id":"m1"}"#,
                    #"{"role":"sandy","text":"أهلين","reply_to":"m1"}"#]
        StubNetwork.install { _ in
            (200, Data(#"{"id":"c5","title":"","messages":[\#(said.joined(separator: ","))]}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        await store.open(api: api, id: "c5")
        var refused = ChatMessage(role: "user", text: "ذكّرني", clientMsgId: "m2")
        refused.failed = true
        refused.failedSend = "m2"
        var lost = ChatMessage(role: "user", text: "ما وصلت", clientMsgId: "m3")
        lost.failed = true
        store.messages += [refused, lost]
        said += [#"{"role":"user","text":"ذكّرني","client_msg_id":"m2"}"#, #"{"role":"sandy","text":"خلصت الشغلة"}"#]
        said.append(#"{"role":"sandy","text":"لقيت تلات فنادق"}"#)
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.map(\.text), ["مرحبا", "أهلين", "ذكّرني", "خلصت الشغلة", "لقيت تلات فنادق",
                                                    "ما وصلت"])
        XCTAssertEqual(store.messages.filter(\.failed).map(\.text), ["ذكّرني", "ما وصلت"])
        XCTAssertEqual(store.messages[2].failedSend, "m2")
        said.append(#"{"role":"sandy","text":"تمام","reply_to":"m2"}"#)
        await store.refresh(api: api)
        XCTAssertEqual(store.messages.filter(\.failed).map(\.text), ["ما وصلت"], "its reply is there")
    }
}
