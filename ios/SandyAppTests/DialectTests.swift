import XCTest
@testable import SandyApp

/// One dialect for everything the app says, and nothing lost in any: `Dialect`.
@MainActor
final class DialectTests: XCTestCase {
    private var savedLang = AppLang.ar
    private var savedDialect = Dialect.palestinian

    override func setUp() {
        super.setUp()
        savedLang = LanguageManager.shared.lang
        savedDialect = LanguageManager.shared.dialect
        LanguageManager.shared.setLang(.ar)
        LanguageManager.shared.setDialect(.palestinian)
    }

    override func tearDown() {
        StubNetwork.uninstall()
        LanguageManager.shared.setDialect(savedDialect)
        LanguageManager.shared.setLang(savedLang)
        super.tearDown()
    }

    private func table(_ key: String) -> L10nValue? {
        let parts = key.split(separator: ".", maxSplits: 1).map(String.init)
        return parts.count == 2 ? L10nRegistry[parts[0]]?.ar[parts[1]] : nil
    }

    private func slots(_ text: String) -> Int { text.components(separatedBy: "%@").count }

    func testADialectSaysOtherwiseOnlyWhatTheTablesSayWithTheSameSlotsAndForms() {
        for dialect in Dialect.allCases where dialect != .palestinian {
            let words = dialect.words
            XCTAssertGreaterThan(words.texts.count, 100, "\(dialect) was not read")
            for (key, text) in words.texts {
                guard case let .text(base)? = table(key) else {
                    XCTFail("\(dialect): \(key) is in no table")
                    continue
                }
                XCTAssertEqual(slots(text), slots(base), "\(dialect): \(key)")
                XCTAssertEqual(text.filter { $0 == "|" }.count, base.filter { $0 == "|" }.count, "\(dialect): \(key)")
                XCTAssertFalse(key.hasPrefix("consent."), "consent is said one way to all")
            }
            for (key, list) in words.lists {
                guard case let .items(base)? = table(key) else {
                    XCTFail("\(dialect): \(key) is in no table")
                    continue
                }
                XCTAssertEqual(list.map(slots), base.map(slots), "\(dialect): \(key)")
            }
            for (base, text) in words.said { XCTAssertEqual(slots(text), slots(base), "\(dialect): \(base)") }
        }
        XCTAssertTrue(Dialect.palestinian.words.texts.isEmpty, "the tables are Palestinian themselves")
    }

    func testTheChosenDialectIsSaidEverywhereAndEnglishIsNot() {
        let lang = LanguageManager.shared
        let english = translate(.en, "common.retry")
        var heard: Set<String> = []
        for dialect in Dialect.allCases {
            lang.setDialect(dialect)
            heard.insert(lang.s("onboarding.dialectTitle"))
            XCTAssertEqual(lang.s("persona.dialect.egyptian"), "مصري", "a dialect's name is its name in all")
            XCTAssertEqual(translate(.en, "common.retry"), english)
        }
        XCTAssertEqual(heard.count, 4, "four of the five ask it in their own words")
        lang.setDialect(.egyptian)
        XCTAssertEqual(said(true, "%@ مش متّصل هلّق، فما بعتّله الأمر.", "x", "المروحة"),
                       "المروحة مش متوصل دلوقتي، فما بعتلوش الأمر.")
        XCTAssertEqual(said(false, "تم", "Done"), "Done")
    }

    /// Chosen in the chat, on a call or on another phone: the next answer brings it.
    func testTheAppFollowsTheDialectTheServerKeeps() async throws {
        let api = TestClient.make()
        api.token = "mine"
        let answer = try XCTUnwrap(HTTPURLResponse(url: URL(string: "https://example.test")!, statusCode: 200,
                                                   httpVersion: nil,
                                                   headerFields: [APIClient.dialectHeader: "gulf"]))
        api.followDialect(answer, sent: "another")
        try await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(LanguageManager.shared.dialect, .palestinian, "an answer to another session changed it")
        api.followDialect(answer, sent: "mine")
        try await Task.sleep(for: .milliseconds(100))
        XCTAssertEqual(LanguageManager.shared.dialect, .gulf)
        XCTAssertEqual(Dialect.current, .gulf, "the widgets read it from here")
    }

    /// In English the dialect is not shown: it is kept, no part of what is reset, and back with Arabic.
    func testEnglishKeepsTheDialectForWhenArabicIsBack() async {
        StubNetwork.install(json: #"{"dialect":"maghrebi","custom_instructions":"","reply_model":"auto","# +
            #""reply_length":"short"}"#)
        LanguageManager.shared.setDialect(.maghrebi)
        LanguageManager.shared.setLang(.en)
        let form = PersonaForm()
        await form.load(api: TestClient.make())
        XCTAssertTrue(form.isHis)
        form.reset(api: TestClient.make())
        XCTAssertEqual(form.dialect, "maghrebi", "a reset in English changed a dialect he cannot see")
        XCTAssertFalse(form.isHis)
        LanguageManager.shared.setLang(.ar)
        XCTAssertTrue(form.isHis)
        XCTAssertEqual(LanguageManager.shared.dialect, .maghrebi)
        XCTAssertEqual(LanguageManager.shared.s("onboarding.dialectTitle"), "بأشمن لهجة نهضرو؟")
    }
}
