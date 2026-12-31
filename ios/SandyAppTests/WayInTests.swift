import XCTest
@testable import SandyApp

/// The ways in to what she does: the field on Today, the page of everything, the log's days.
@MainActor
final class WayInTests: XCTestCase {
    override func tearDown() {
        ChatPrefill.shared.line = nil
        ChatPrefill.shared.text = nil
        _ = DeepLinkRouter.shared.take()
        StubNetwork.uninstall()
        super.tearDown()
    }

    /// What he writes on Today is said in the chat; an example only waits in the chat's field.
    func testTheFieldSaysAndAnExampleWaits() {
        ChatPrefill.shared.say("ذكّرني بالبنك")
        XCTAssertEqual(ChatPrefill.shared.line, "ذكّرني بالبنك")
        XCTAssertNil(ChatPrefill.shared.text)
        XCTAssertEqual(DeepLinkRouter.shared.take(), .chat)

        ChatPrefill.shared.line = nil
        ChatPrefill.shared.open("كم صرفت؟")
        XCTAssertNil(ChatPrefill.shared.line, "an example went without him sending it")
        XCTAssertEqual(ChatPrefill.shared.text, "كم صرفت؟")
        XCTAssertEqual(DeepLinkRouter.shared.take(), .chat)
    }

    /// The keyboard's «send» was a new line in the field that grows; pasted lines are not a send.
    func testTheKeyboardsSendSendsTheLine() {
        XCTAssertEqual(AskBar.sent("صرفت ٢٠", "صرفت ٢٠\n"), "صرفت ٢٠")
        XCTAssertEqual(AskBar.sent("remind me tomorow", "remind me tomorrow\n"), "remind me tomorrow")
        XCTAssertEqual(AskBar.sent("صرفت ٢٠", "صرفت\n ٢٠"), "صرفت ٢٠", "pressed in the middle of the line")
        XCTAssertNil(AskBar.sent("صرفت", "صرفت "))
        XCTAssertNil(AskBar.sent("", "حليب\nخبز"))
        XCTAssertNil(AskBar.sent("حليب\nخبز", "حليب\nخب"))
    }

    /// The chat opens and his line arrives together: both wait for the same start, asked once.
    func testTheChatStartsOnceForTwoWhoWait() async {
        StubNetwork.install { _ in (200, Data(#"{"items": []}"#.utf8)) }
        StubNetwork.delay("GET", by: 0.2)
        let chat = ChatStore(), api = TestClient.make()
        XCTAssertFalse(chat.isReady)
        async let first: Void = chat.bootstrap(api: api)
        async let second: Void = chat.bootstrap(api: api)
        _ = await (first, second)
        XCTAssertTrue(chat.isReady)
        XCTAssertEqual(StubNetwork.requests.filter { $0.url?.path == "/api/conversations" }.count, 1)
    }

    /// Everything she can do has its name and the words that ask for it, in both languages, once.
    func testEverythingSheDoesIsNamed() {
        let all = Ability.groups.flatMap(\.abilities)
        XCTAssertEqual(Set(all.map(\.id)).count, all.count)
        for lang in [AppLang.ar, .en] {
            for group in Ability.groups {
                let key = "everything.group." + group.key
                XCTAssertNotEqual(translate(lang, key), key)
            }
            for ability in all {
                for key in ["everything." + ability.id, "everything." + ability.id + ".say"] {
                    XCTAssertNotEqual(translate(lang, key), key, "no \(lang) words for \(key)")
                }
            }
        }
    }

    /// Each day of the log is a card: its first line opens it and its last closes it.
    func testEachDayOfTheLogIsOneCard() {
        func entry(_ id: String, _ at: String) -> LogEntry {
            LogEntry(id: id, kind: "note", text: id, at: at, data: nil, source: nil)
        }
        let rows = LogLine.placed(LogLine.lines(of: [
            entry("a", "2026-12-30T12:00:00Z"), entry("b", "2026-12-30T11:00:00Z"),
            entry("c", "2026-12-28T12:00:00Z")]))
        let lines = rows.filter(\.isEntry)
        XCTAssertEqual(lines.map(\.id), ["a", "b", "c"])
        XCTAssertEqual(lines.map(\.first), [true, false, true])
        XCTAssertEqual(lines.map(\.last), [false, true, true])
    }
}
