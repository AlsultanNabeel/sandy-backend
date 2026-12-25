import XCTest
@testable import SandyApp

/// The pieces under a reply (`parts` on the stream's last event): read defensively, one undo
/// button at most, and a button that says its words as his next message.
@MainActor
final class ChatPartsTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        UserDefaults.standard.removeObject(forKey: "sandy_current_conv.")
    }

    private func json(_ text: String) -> Any? {
        try? JSONSerialization.jsonObject(with: Data(text.utf8))
    }

    private func done(_ text: String) -> ChatReply {
        APIClient.doneReply(json(text) as? [String: Any] ?? [:])
    }

    private func settle(until finished: () -> Bool) async {
        for _ in 0..<40 where !finished() { try? await Task.sleep(nanoseconds: 50_000_000) }
    }

    func testEveryShapeReads() throws {
        let parts = ChatPart.list(json(#"""
        [{"type":"callout","tone":"warn","text":"قربت من الحد"},
         {"type":"chart","kind":"bar","title":"مصاريف","unit":"₪",
          "points":[{"label":"أكل","value":120},{"label":"مواصلات","value":40.5}]},
         {"type":"link","url":"https://example.com/a","title":"صفحة","site":"example.com"},
         {"type":"action","do":"undo","label":"تراجع","turn":"abcdefgh12"},
         {"type":"action","do":"send","label":"اه","text":"اه"}]
        """#))
        XCTAssertEqual(parts.count, 5)
        XCTAssertEqual(parts[0], .callout(tone: .warn, text: "قربت من الحد"))
        guard case .chart(let chart) = parts[1] else { return XCTFail("no chart") }
        XCTAssertEqual(chart.kind, .bar)
        XCTAssertEqual(chart.unit, "₪")
        XCTAssertEqual(chart.points.map(\.value), [120, 40.5])
        XCTAssertEqual(parts[2], .link(url: try XCTUnwrap(URL(string: "https://example.com/a")),
                                       title: "صفحة", site: "example.com"))
        XCTAssertEqual(parts[3], .undo(label: "تراجع", turn: "abcdefgh12"))
        XCTAssertEqual(parts[4], .send(label: "اه", text: "اه"))
    }

    /// A part it cannot show drops alone; the rest of the reply's parts stay.
    func testWhatCannotBeShownIsSkippedAlone() {
        let parts = ChatPart.list(json(#"""
        [{"type":"poll","question":"?"},
         {"type":"action","do":"pay","label":"ادفع"},
         {"type":"callout","tone":"loud","text":"x"},
         {"type":"callout","tone":"info"},
         {"type":"chart","kind":"bar","title":"t","points":[{"label":"a","value":1}]},
         {"type":"chart","kind":"pie","title":"t","points":[{"label":"a","value":1},{"label":"b","value":2}]},
         {"type":"chart","kind":"line","title":"t","points":[{"label":"a","value":true},{"label":"b","value":2}]},
         {"type":"chart","kind":"line","title":"t","points":[{"label":"a"},{"label":"b","value":2}]},
         {"type":"link","url":"http://example.com"},
         {"type":"link","url":"javascript:alert(1)"},
         {"type":"link","url":"https://bank.com@evil.io/"},
         {"type":"link","url":"https://localhost/"},
         {"type":"action","do":"undo","label":"تراجع"},
         {"type":"action","do":"send","text":"اه"},
         {"type":"action","do":"connect","label":"اربط","text":"كمّلي"},
         {"type":"callout","tone":3,"text":"x"},
         "text", 7, null,
         {"type":"callout","tone":"done","text":"تمّ"}]
        """#))
        XCTAssertEqual(parts, [.callout(tone: .done, text: "تمّ")])
        XCTAssertEqual(ChatPart.list(json(#"{"type":"callout"}"#)), [])
        XCTAssertEqual(ChatPart.list(nil), [])
    }

    /// An old server, or the switch off: no `parts`, and the reply reads exactly as before.
    func testNoPartsIsTheChatAsBefore() {
        let reply = done(#"{"done":true,"reply":"تمام","undo":{"turn":"abcdefgh12","label":"«حليب»"}}"#)
        XCTAssertEqual(reply.parts, [])
        XCTAssertEqual(reply.undoForBar, ChatUndo(turn: "abcdefgh12", label: "«حليب»"))
        XCTAssertEqual(done(#"{"done":true,"reply":"x","parts":"oops"}"#).parts, [])
    }

    /// The undo button under the reply replaces the bar: never two undo buttons for one reply.
    func testAnUndoButtonTakesTheBarsPlace() {
        let both = done(#"""
        {"done":true,"reply":"شلته","undo":{"turn":"abcdefgh12","label":"«حليب»"},
         "parts":[{"type":"action","do":"undo","label":"تراجع","turn":"abcdefgh12"}]}
        """#)
        XCTAssertNil(both.undoForBar)
        XCTAssertEqual(both.parts, [.undo(label: "تراجع", turn: "abcdefgh12")])
        let other = done(#"""
        {"done":true,"reply":"شلته","undo":{"turn":"abcdefgh12","label":"«حليب»"},
         "parts":[{"type":"action","do":"send","label":"اه","text":"اه"}]}
        """#)
        XCTAssertNotNil(other.undoForBar)
    }

    /// A send button says its words as his message, once: the question's buttons go with it.
    func testASendButtonSendsItsWordsAsHisMessage() async throws {
        StubNetwork.install { request in
            request.url?.path == "/api/agent/stream"
                ? (200, Data("data: {\"reply\":\"تمام، بعتّها\",\"done\":true}\n\n".utf8))
                : (200, Data(#"{"ok":true}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        let question = ChatMessage(role: "sandy", text: "أبعتها؟",
                                   parts: [.send(label: "اه", text: "اه"), .send(label: "لا", text: "لا"),
                                           .callout(tone: .info, text: "بتنبعت باسمك")])
        store.messages = [question]

        let reply = await store.act(api: api, .send(label: "اه", text: "اه"), on: question.id)
        XCTAssertEqual(reply, "تمام، بعتّها")
        let sent = StubNetwork.requests.filter { $0.url?.path == "/api/agent/stream" }
        XCTAssertEqual(sent.count, 1)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: sent[0])) as? [String: Any])
        XCTAssertEqual(body["message"] as? String, "اه")
        XCTAssertEqual(store.messages.map(\.role), ["sandy", "user", "sandy"])
        XCTAssertEqual(store.messages[0].parts, [.callout(tone: .info, text: "بتنبعت باسمك")])
        await settle {
            StubNetwork.requests.contains { $0.httpMethod == "GET" && $0.url?.path == "/api/conversations" }
        }
    }

    /// The undo button runs `POST /api/undo` once and goes; refused, it comes back to try again.
    func testTheUndoButtonRunsOnceAndComesBackWhenRefused() async throws {
        var refuse = true
        StubNetwork.install { request in
            request.url?.path == "/api/undo" && refuse ? (500, Data(#"{"error":"x"}"#.utf8))
                                                       : (200, Data(#"{"ok":true}"#.utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        let undo = ChatPart.undo(label: "تراجع", turn: "abcdefgh12")
        let reply = ChatMessage(role: "sandy", text: "شلت الحليب", parts: [undo])
        store.messages = [reply]

        _ = await store.act(api: api, undo, on: reply.id)
        XCTAssertEqual(store.messages[0].parts, [undo], "a refused undo lost its button")

        refuse = false
        _ = await store.act(api: api, undo, on: reply.id)
        XCTAssertEqual(store.messages[0].parts, [])
        let undos = StubNetwork.requests.filter { $0.url?.path == "/api/undo" }
        XCTAssertEqual(undos.count, 2)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: undos[1])) as? [String: Any])
        XCTAssertEqual(body["turn"] as? String, "abcdefgh12")
        _ = await store.act(api: api, undo, on: reply.id)
        XCTAssertEqual(StubNetwork.requests.filter { $0.url?.path == "/api/undo" }.count, 2, "it ran twice")
    }

    /// After the undo button, a short line under the reply says what came back: the server's
    /// `said` when it sends one, else the app's own words; nothing when it was refused.
    func testAnUndoneReplySaysSoUnderIt() async {
        var answer = #"{"ok":true,"said":"رجّعت الحليب"}"#
        StubNetwork.install { request in
            request.url?.path == "/api/undo" ? (200, Data(answer.utf8)) : (200, Data("{}".utf8))
        }
        let api = TestClient.make()
        let store = ChatStore()
        let undo = ChatPart.undo(label: "تراجع", turn: "abcdefgh12")
        let reply = ChatMessage(role: "sandy", text: "شلت الحليب", parts: [undo])
        store.messages = [reply]
        _ = await store.act(api: api, undo, on: reply.id)
        XCTAssertEqual(store.messages[0].undoneLine, "رجّعت الحليب", "the server's words were not shown")

        answer = #"{"ok":true}"#
        let older = ChatMessage(role: "sandy", text: "شلت الخبز", parts: [undo])
        store.messages = [older]
        _ = await store.act(api: api, undo, on: older.id)
        XCTAssertEqual(store.messages[0].undoneLine, LanguageManager.shared.s("chat.undo.line"))
        XCTAssertNotEqual(store.messages[0].undoneLine, "chat.undo.line", "the app's line is missing a string")
    }

    /// The history keeps a reply's notes, charts and links, never its buttons, and a `parts` that
    /// does not read never keeps the conversation from opening.
    func testTheHistoryKeepsPartsButNotButtons() async throws {
        StubNetwork.install(json: #"""
        {"title":"","messages":[
          {"role":"sandy","text":"هاي","parts":[{"type":"callout","tone":"info","text":"ملاحظة"},
            {"type":"action","do":"send","label":"اه","text":"اه"},{"type":"weird"}]},
          {"role":"sandy","text":"وهاي","parts":"x"}]}
        """#)
        let r = try await TestClient.make().getConversation(id: "c1")
        XCTAssertEqual(r.messages.map(\.parts), [[.callout(tone: .info, text: "ملاحظة")], []])
    }

    /// What goes to the history for a reply: its parts without the buttons.
    func testSavingAReplySendsItsPartsWithoutButtons() async throws {
        StubNetwork.install(json: #"{"ok":true}"#)
        try await TestClient.make().appendMessage(
            cid: "c1", role: "sandy", text: "t",
            parts: [.callout(tone: .done, text: "تمّ"), .undo(label: "تراجع", turn: "abcdefgh12")])
        let saved = try XCTUnwrap(StubNetwork.requests.last)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: saved)) as? [String: Any])
        let parts = try XCTUnwrap(body["parts"] as? [[String: Any]])
        XCTAssertEqual(parts.count, 1)
        XCTAssertEqual(parts[0]["type"] as? String, "callout")
        XCTAssertEqual(parts[0]["tone"] as? String, "done")
    }

    /// A comparison reads with its rows and sources; a best out of range is dropped, a row with a
    /// cell missing drops the whole part, and the reply's table goes when the card draws it.
    func testAComparisonReads() throws {
        let parts = ChatPart.list(json(#"""
        [{"type":"compare","title":"آيفون ولا سامسونج","summary":"آيفون أرخص.","items":["iPhone","Galaxy"],
          "rows":[{"label":"السعر","values":["799","859"],"best":0},{"label":"البطارية","values":["22","27"],"best":5}],
          "sources":[{"url":"https://apple.com/x","site":"apple.com"},{"url":"http://bad.com"}]},
         {"type":"compare","title":"x","items":["a","b"],"rows":[{"label":"r","values":["1"]}]}]
        """#))
        XCTAssertEqual(parts.count, 1)
        let compare = try XCTUnwrap(parts.compare)
        XCTAssertEqual(compare.items, ["iPhone", "Galaxy"])
        XCTAssertEqual(compare.rows.map(\.best), [0, nil])
        XCTAssertEqual(compare.sources.map(\.site), ["apple.com"])
        let kept = try JSONDecoder().decode(KeptParts.self, from: JSONEncoder().encode(parts))
        XCTAssertEqual(kept.parts, parts, "a comparison kept on the phone reads back the same")
        let reply = "آيفون أرخص.\n\n| | iPhone | Galaxy |\n|---|---|---|\n| السعر | 799 | 859 |\n\nالمصادر تحت."
        XCTAssertEqual(parts.shownText(reply), "آيفون أرخص.\n\nالمصادر تحت.")
        XCTAssertEqual(parts.shownText("آيفون أرخص. | | iPhone | Galaxy |"), "آيفون أرخص.")
        XCTAssertEqual([ChatPart]().shownText(reply), reply)
    }
}
