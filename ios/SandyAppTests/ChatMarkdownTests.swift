import XCTest
@testable import SandyApp

/// Sandy's replies come with Markdown in them. They are shown read, never as their marks:
/// headings, lists, quotes, code, tables and links, and a reply still streaming in reads
/// the same way with its last block unfinished.
final class ChatMarkdownTests: XCTestCase {
    func testBlocksOfAReply() {
        let text = """
        ## 3 أسباب

        مترين **مش** بعيد.

        1. الهوائي
        2. الشبكة 5 غيغا

        - واحد
        - اتنين

        > جرّب تبعّدها

        ---
        """
        XCTAssertEqual(ChatMarkdown.blocks(text), [
            .heading(2, "3 أسباب"),
            .paragraph("مترين **مش** بعيد."),
            .list(ordered: true, items: ["الهوائي", "الشبكة 5 غيغا"]),
            .list(ordered: false, items: ["واحد", "اتنين"]),
            .quote("جرّب تبعّدها"),
            .rule,
        ])
    }

    /// 16 Dec: Sandy's hotels came as numbered items with points under each, and every item was
    /// numbered 1: the points ended the list and the next item began a new one. The points are
    /// the item's own, indented or not, and the count goes on.
    func testPointsUnderANumberedItemKeepItsCount() {
        let text = """
        1. **Hotel Sol**
        - 95 EUR
        - 8.6
        2. **Hostal Centro**
           - 99 EUR

           - 8.2
        3. **Hotel Mayor**
           near the square
        """
        XCTAssertEqual(ChatMarkdown.blocks(text), [
            .list(ordered: true, items: ["**Hotel Sol**\n• 95 EUR\n• 8.6",
                                         "**Hostal Centro**\n• 99 EUR\n• 8.2",
                                         "**Hotel Mayor**\nnear the square"]),
        ])
    }

    /// Final audit: with a paragraph between two items every item was numbered 1 again.
    func testANumberedItemAfterAParagraphKeepsItsNumber() {
        let text = "1. افتح الراوتر\nمن المتصفح.\n\n2. غيّر القناة\n3. احفظ\n\nخلص.\n\n٤. جرّب"
        XCTAssertEqual(ChatMarkdown.blocks(text), [
            .list(ordered: true, items: ["افتح الراوتر"]),
            .paragraph("من المتصفح."),
            .list(ordered: true, items: ["غيّر القناة", "احفظ"], start: 2),
            .paragraph("خلص."),
            .list(ordered: true, items: ["جرّب"], start: 4),
        ])
        XCTAssertTrue(ChatMarkdown.plain(text).contains("2. غيّر القناة\n3. احفظ"))
    }

    func testLinesOfOneParagraphStayTogether() {
        XCTAssertEqual(ChatMarkdown.blocks("سطر أول\nسطر تاني\n\nفقرة تانية"),
                       [.paragraph("سطر أول\nسطر تاني"), .paragraph("فقرة تانية")])
    }

    func testCodeKeepsItsLinesAndLanguage() {
        let text = "قبل\n```c\nint x = 1;\n  // two **not bold**\n```\nبعد"
        XCTAssertEqual(ChatMarkdown.blocks(text), [
            .paragraph("قبل"),
            .code(language: "c", body: "int x = 1;\n  // two **not bold**"),
            .paragraph("بعد"),
        ])
    }

    func testCodeStillStreamingIsCodeSoFar() {
        XCTAssertEqual(ChatMarkdown.blocks("خذ:\n```python\nprint(1)\n"),
                       [.paragraph("خذ:"), .code(language: "python", body: "print(1)")])
    }

    func testCodeFencedOnOneLineDoesNotSwallowTheRest() {
        XCTAssertEqual(ChatMarkdown.blocks("```git status```\n\nبعدها **ارفع**"),
                       [.paragraph("```git status```"), .paragraph("بعدها **ارفع**")])
    }

    func testTable() {
        let text = "| النوع | كغ |\n|---|---:|\n| لوز | 20 |\n| كاجو | 12 |"
        XCTAssertEqual(ChatMarkdown.blocks(text),
                       [.table(header: ["النوع", "كغ"], rows: [["لوز", "20"], ["كاجو", "12"]])])
    }

    func testALinkShowsItsWordsNotItsMarks() {
        let shown = ChatMarkdown.inline("شوف [هون](https://mostaql.com/p/1) هلأ")
        XCTAssertEqual(String(shown.characters), "شوف هون هلأ")
        XCTAssertEqual(shown.runs.compactMap(\.link).first, URL(string: "https://mostaql.com/p/1"))
    }

    func testBoldMarksAreReadAndBareLinksStillWork() {
        let shown = ChatMarkdown.inline("هاد **مهم** وهاد https://example.com")
        XCTAssertEqual(String(shown.characters), "هاد مهم وهاد https://example.com")
        XCTAssertEqual(shown.runs.compactMap(\.link).first, URL(string: "https://example.com"))
    }

    func testTheAppsOwnLinksStayTappable() {
        let shown = ChatMarkdown.inline("افتح [المتصفح](sandy://browser/live/abc)")
        XCTAssertEqual(shown.runs.compactMap(\.link).first, URL(string: "sandy://browser/live/abc"))
    }

    func testPlainTextForCopyHasNoMarks() {
        XCTAssertEqual(ChatMarkdown.plain("## عنوان\n\n**مهم** و [رابط](https://a.b)\n\n- واحد"),
                       "عنوان\n\nمهم و رابط\n\n• واحد")
    }
}
