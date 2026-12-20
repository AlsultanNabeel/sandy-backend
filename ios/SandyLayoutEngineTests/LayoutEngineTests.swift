import XCTest
@testable import SandyLayoutEngine

/// The customization engine (`UI_CUSTOMIZATION.md` 8.1): every operation changes only what it
/// names, a bad document is cleaned and never crashes, and the costs stay linear.
final class LayoutEngineTests: XCTestCase {
    private func today(_ doc: LayoutDocument) -> LayoutPage { doc.page("today")! }
    private func what(_ page: LayoutPage) -> [String] { page.components.map(\.what) }

    func testTheInitialDocumentIsTheBuiltInPagesAsTheyStart() {
        let doc = LayoutDocument.initial
        XCTAssertEqual(doc.pages.map(\.id), ComponentCatalog.builtinPages)
        XCTAssertEqual(what(today(doc)),
                       (ComponentCatalog.sections["today"] ?? []).map { "section:" + $0 }
                       + ["feature:focus", "feature:home", "feature:robot"])
        XCTAssertEqual(doc.page("life")?.components, [])
    }

    func testAddAndRemove() throws {
        var doc = LayoutDocument.initial
        let fan = ComponentCatalog.make(.device, "fan")
        try doc.add(fan, to: "today", at: 0)
        XCTAssertEqual(today(doc).components.first?.id, fan.id)
        try doc.remove(fan.id)
        XCTAssertFalse(what(today(doc)).contains("device:fan"))
        XCTAssertThrowsError(try doc.remove("c_nothere000")) { error in
            XCTAssertEqual(error as? LayoutError, .noSuchComponent("c_nothere000"))
        }
    }

    func testRemovingTheLastInstanceOfAPartKeepsItOffItsOwnPage() throws {
        var doc = LayoutDocument.initial
        let habits = today(doc).components.first { $0.ref == "habits" }!
        let twin = try doc.duplicate(habits.id)
        try doc.remove(habits.id)
        XCTAssertTrue(today(doc).dismissed.isEmpty)   // another instance is still on the page
        try doc.remove(twin)
        XCTAssertEqual(today(doc).dismissed, ["section:habits"])
        try doc.add(ComponentCatalog.make(.section, "habits"), to: "home")
        XCTAssertTrue(today(doc).dismissed.isEmpty)   // placed again, anywhere
    }

    func testMoveWithinAndBetweenPages() throws {
        var doc = LayoutDocument.initial
        let first = today(doc).components[0]
        try doc.move(first.id, at: 2)
        XCTAssertEqual(today(doc).components[2].id, first.id)
        try doc.move(first.id, to: "home", at: 0)
        XCTAssertEqual(doc.page("home")?.components.first?.id, first.id)
        XCTAssertFalse(today(doc).components.contains { $0.id == first.id })
        XCTAssertThrowsError(try doc.move(first.id, to: "nowhere"))
    }

    func testDuplicateKeepsTheThingSizeAndConfigWithItsOwnID() throws {
        var doc = LayoutDocument.initial
        var fan = ComponentCatalog.make(.device, "fan")
        fan.span = 12
        fan.config = ["controls": "main"]
        try doc.add(fan, to: "today", at: 0)
        let twin = try doc.duplicate(fan.id)
        let copy = doc.component(twin)!
        XCTAssertNotEqual(twin, fan.id)
        XCTAssertEqual(today(doc).components[1].id, twin)
        XCTAssertEqual([copy.ref, String(copy.span), copy.config["controls"]!], ["fan", "12", "main"])
    }

    func testResizingOneComponentLeavesEveryOtherAsItWas() throws {
        var doc = LayoutDocument.initial
        let before = today(doc).components
        let target = before.last!.id
        try doc.resize(target, span: 3, height: .large, style: .card, iconSize: .large, newline: true)
        for (old, new) in zip(before, today(doc).components) where old.id != target {
            XCTAssertEqual(old, new)
        }
        let changed = doc.component(target)!
        XCTAssertEqual(changed.span, 3)
        XCTAssertEqual(changed.height, .large)
        XCTAssertEqual(changed.style, .card)
        XCTAssertTrue(changed.newline)
    }

    func testSizesAreClampedToWhatTheKindMayTake() throws {
        var doc = LayoutDocument.initial
        let part = today(doc).components[0].id
        try doc.resize(part, span: 2, style: .icon)
        XCTAssertEqual(doc.component(part)?.span, 6)        // a part is at least half a row
        XCTAssertEqual(doc.component(part)?.style, .tile)   // and has no style of its own
        let fan = ComponentCatalog.make(.device, "fan")
        try doc.add(fan, to: "today")
        XCTAssertEqual(doc.component(fan.id)?.span, 0)      // its own width
        try doc.resize(fan.id, span: 40, height: .compact)
        XCTAssertEqual(doc.component(fan.id)?.span, 12)
        XCTAssertEqual(doc.component(fan.id)?.height, .regular)
        try doc.configure(fan.id, "label", String(repeating: "x", count: 90))
        XCTAssertEqual(doc.component(fan.id)?.config["label"]?.count, ComponentCatalog.maxTitle)
        try doc.configure(fan.id, "evil", "y")
        XCTAssertNil(doc.component(fan.id)?.config["evil"])
    }

    func testHideAndRestore() throws {
        var doc = LayoutDocument.initial
        let id = today(doc).components[0].id
        try doc.setHidden(id, true)
        XCTAssertFalse(today(doc).visible.contains { $0.id == id })
        XCTAssertTrue(today(doc).components.contains { $0.id == id })
        try doc.setHidden(id, false)
        XCTAssertTrue(today(doc).visible.contains { $0.id == id })
    }

    func testHisPagesMadeRenamedMovedAndDeletedWithEveryLinkToThem() throws {
        var doc = LayoutDocument.initial
        let kitchen = try doc.createPage(title: "  المطبخ  ")
        let desk = try doc.createPage(title: "المكتب")
        XCTAssertEqual(doc.page(kitchen)?.title, "المطبخ")
        try doc.add(ComponentCatalog.make(.page, kitchen), to: "today")
        XCTAssertThrowsError(try doc.add(ComponentCatalog.make(.page, desk), to: desk))
        try doc.renamePage(kitchen, to: "مطبخي")
        XCTAssertThrowsError(try doc.renamePage("today", to: "x"))
        XCTAssertThrowsError(try doc.createPage(title: "   "))
        try doc.movePage(desk, to: 0)
        XCTAssertEqual(doc.pages.map(\.id), ComponentCatalog.builtinPages + [desk, kitchen])
        try doc.deletePage(kitchen)
        XCTAssertNil(doc.page(kitchen))
        XCTAssertFalse(what(today(doc)).contains("page:" + kitchen))
        XCTAssertThrowsError(try doc.deletePage("home"))
    }

    func testEmptyPagesAndReset() throws {
        var doc = LayoutDocument.initial
        let mine = try doc.createPage(title: "فاضية")
        XCTAssertEqual(doc.page(mine)?.components, [])
        XCTAssertTrue(GridPacker.rows(doc.page(mine)!.components) { $0.span }.isEmpty)
        let habits = today(doc).components.first { $0.ref == "habits" }!.id
        try doc.move(habits, to: mine)
        try doc.resetPage("today")
        XCTAssertTrue(what(today(doc)).contains("section:habits"))
        XCTAssertFalse(what(doc.page(mine)!).contains("section:habits"))
        try doc.add(ComponentCatalog.make(.feature, "weather"), to: mine)
        try doc.resetPage(mine)
        XCTAssertEqual(doc.page(mine)?.components, [])
    }

    func testSaveAndRestoreRoundTripsAndTheServersShapeDecodes() throws {
        var doc = LayoutDocument.initial
        try doc.add(ComponentCatalog.make(.device, "fan"), to: "today", at: 0)
        _ = try doc.createPage(title: "المطبخ")
        let data = try JSONEncoder().encode(doc)
        XCTAssertEqual(try JSONDecoder().decode(LayoutDocument.self, from: data), doc)
        let server = Data("""
        {"version": 2, "rev": 4, "can_undo": true, "pages": [{"id": "today", "kind": "builtin",
         "components": [{"id": "c_aaaaaaaaaa", "kind": "feature", "ref": "focus", "span": 6,
                         "icon_size": "large", "style": "card"}]}]}
        """.utf8)
        let read = try JSONDecoder().decode(LayoutDocument.self, from: server)
        XCTAssertEqual(read.rev, 4)
        XCTAssertTrue(read.canUndo)
        XCTAssertEqual(read.pages[0].components[0].iconSize, .large)
        XCTAssertEqual(read.pages[0].components[0].height, .regular)
    }

    func testAnUnknownKindOrValueFromANewerServerIsLeftOutNotFatal() throws {
        let json = Data("""
        {"pages": [{"id": "today", "components": [
            {"id": "c_aaaaaaaaaa", "kind": "hologram", "ref": "x"}, 7, "nonsense",
            {"id": "c_bbbbbbbbbb", "kind": "feature", "ref": "focus", "style": "neon", "span": "wide"}]},
          {"id": "../etc"}, {"id": "p_cccccccccc", "title": ""}, 42]}
        """.utf8)
        let doc = try JSONDecoder().decode(LayoutDocument.self, from: json).sanitized()
        XCTAssertEqual(today(doc).components.map(\.id), ["c_bbbbbbbbbb"])
        XCTAssertEqual(today(doc).components[0].style, .tile)
        XCTAssertEqual(today(doc).components[0].span, 4)
        XCTAssertEqual(doc.pages.map(\.id), ComponentCatalog.builtinPages + ["p_cccccccccc"])
        XCTAssertFalse(doc.page("p_cccccccccc")!.title.isEmpty)
    }

    func testSanitizedMakesIDsUniqueAndDropsWhatIsGone() {
        let dup = LayoutComponent(id: "c_same000000", kind: .feature, ref: "focus", span: 4)
        let gone = LayoutComponent(id: "c_gone000000", kind: .device, ref: "ghost", span: 6)
        let link = LayoutComponent(id: "c_link000000", kind: .page, ref: "p_missing000", span: 6)
        let doc = LayoutDocument(pages: [LayoutPage(id: "today", kind: .builtin, components: [dup, dup, gone, link])])
            .sanitized(devices: ["fan"])
        XCTAssertEqual(today(doc).components.count, 2)
        XCTAssertEqual(Set(today(doc).components.map(\.id)).count, 2)
        XCTAssertEqual(doc.pages.count, ComponentCatalog.builtinPages.count)
    }

    func testRowsFollowSpansAndNewlinesWithoutStretching() {
        func c(_ span: Int, newline: Bool = false) -> LayoutComponent {
            LayoutComponent(id: LayoutID.component(), kind: .feature, ref: "focus", span: span, newline: newline)
        }
        let rows = GridPacker.rows([c(4), c(4), c(4), c(6), c(8), c(3, newline: true), c(12)]) { $0.span }
        XCTAssertEqual(rows.map(\.spans), [[4, 4, 4], [6], [8], [3], [12]])
        let device = LayoutComponent(id: "c_fan0000000", kind: .device, ref: "fan", span: 0)
        XCTAssertEqual(GridPacker.resolved(device) { _ in true }, 12)
        XCTAssertEqual(GridPacker.resolved(device) { _ in false }, 6)
        XCTAssertEqual(GridPacker.rows([c(99)]) { $0.span }.first?.spans, [12])
    }

    func testUndoAndRedoAndANewEditClearsRedo() throws {
        var history = LayoutHistory<LayoutDocument>()
        var doc = LayoutDocument.initial
        let start = doc
        try doc.add(ComponentCatalog.make(.feature, "weather"), to: "today")
        history.record(start, now: doc)
        history.record(doc, now: doc)                 // no change, nothing recorded
        let back = history.undo(from: doc)
        XCTAssertEqual(back, start)
        XCTAssertTrue(history.canRedo)
        XCTAssertEqual(history.redo(from: start), doc)
        _ = history.undo(from: doc)
        var other = start
        try other.add(ComponentCatalog.make(.feature, "photos"), to: "today")
        history.record(start, now: other)
        XCTAssertFalse(history.canRedo)
        var capped = LayoutHistory<Int>(limit: 3)
        for i in 0..<10 { capped.record(i, now: i + 1) }
        XCTAssertEqual(capped.past, [7, 8, 9])
    }

    func testOnlyTheChangedPageIsReported() throws {
        let old = LayoutDocument.initial
        var doc = old
        let mine = try doc.createPage(title: "x")
        try doc.add(ComponentCatalog.make(.feature, "weather"), to: "home")
        XCTAssertEqual(doc.changedPages(since: old), ["home", mine])
        XCTAssertEqual(doc.changedPages(since: doc), [])
        var gone = doc
        try gone.deletePage(mine)
        XCTAssertEqual(gone.changedPages(since: doc), [mine])
    }

    func testCapsHold() throws {
        var doc = LayoutDocument.initial
        let mine = try doc.createPage(title: "كبيرة")
        for _ in 0..<ComponentCatalog.maxPerPage { try doc.add(ComponentCatalog.make(.feature, "focus"), to: mine) }
        XCTAssertThrowsError(try doc.add(ComponentCatalog.make(.feature, "focus"), to: mine)) { error in
            XCTAssertEqual(error as? LayoutError, .full)
        }
        for i in 0..<40 { _ = try? doc.createPage(title: "p\(i)") }
        XCTAssertEqual(doc.pages.count, ComponentCatalog.maxPages)
    }

    /// 600 components: every operation and the packing stay well inside a frame on CI's Mac.
    func testALargeLayoutStaysFast() throws {
        var doc = LayoutDocument.initial
        var pageIDs: [String] = []
        for i in 0..<5 { pageIDs.append(try doc.createPage(title: "p\(i)")) }
        for i in 0..<(ComponentCatalog.maxTotal - doc.componentCount) {
            try doc.add(ComponentCatalog.make(i % 2 == 0 ? .feature : .device, i % 2 == 0 ? "focus" : "fan"),
                        to: pageIDs[i % pageIDs.count])
        }
        XCTAssertEqual(doc.componentCount, ComponentCatalog.maxTotal)
        let start = Date()
        for _ in 0..<50 {
            let page = doc.page(pageIDs[0])!
            try doc.move(page.components[0].id, at: page.components.count)
            _ = GridPacker.rows(doc.page(pageIDs[0])!.components) { GridPacker.resolved($0) { _ in false } }
            _ = doc.sanitized()
            _ = doc.changedPages(since: LayoutDocument.initial)
        }
        XCTAssertLessThan(Date().timeIntervalSince(start), 5)
        XCTAssertThrowsError(try doc.add(ComponentCatalog.make(.feature, "focus"), to: "today"))
    }

    func testRepeatedEditsKeepTheDocumentValid() throws {
        var doc = LayoutDocument.initial
        let id = today(doc).components[0].id
        for i in 0..<200 {
            try doc.move(id, to: i % 2 == 0 ? "home" : "today", at: i % 5)
            try doc.resize(id, span: i % 13)
            if i % 7 == 0 { _ = try doc.duplicate(id) }
        }
        XCTAssertEqual(doc.sanitized(), doc)
        XCTAssertEqual(Set(doc.pages.flatMap { $0.components.map(\.id) }).count, doc.componentCount)
    }
}
