import Foundation

/// Why an edit could not be made. The editor never offers these; talk and a stale draft can.
enum LayoutError: Error, Equatable {
    case noSuchPage(String)
    case noSuchComponent(String)
    /// A page or the whole document is at its cap.
    case full
    /// Not allowed here: a page's link on itself, a built-in page renamed or deleted, no title.
    case notAllowed
}

// The operations, the same as the server's (`features/screen_layout.py`). Each changes only what
// it names; resizing one component never touches another.
extension LayoutDocument {
    /// Every built-in page as it starts: its parts in order, then its starter shortcuts. The ids
    /// are the server's (`migrated_id`) only when it sends them; a phone with no answer yet uses
    /// these, and the server's document replaces them on the first read.
    static var initial: LayoutDocument {
        LayoutDocument(pages: ComponentCatalog.builtinPages.map(LayoutDocument.builtinPage))
    }

    static func builtinPage(_ id: String) -> LayoutPage {
        let parts = (ComponentCatalog.sections[id] ?? []).map {
            ComponentCatalog.make(.section, $0, id: "m_section_" + $0)
        }
        let shortcuts = (ComponentCatalog.starter[id] ?? []).map {
            ComponentCatalog.make(.feature, $0, id: "m_feature_" + $0)
        }
        return LayoutPage(id: id, kind: .builtin, components: parts + shortcuts)
    }

    // MARK: Lookups

    func pageIndex(_ id: String) -> Int? { pages.firstIndex { $0.id == id } }

    /// (page index, component index) of an instance.
    func locate(_ componentID: String) -> (page: Int, index: Int)? {
        for (p, page) in pages.enumerated() {
            if let i = page.components.firstIndex(where: { $0.id == componentID }) { return (p, i) }
        }
        return nil
    }

    func component(_ id: String) -> LayoutComponent? {
        locate(id).map { pages[$0.page].components[$0.index] }
    }

    var componentCount: Int { pages.reduce(0) { $0 + $1.components.count } }

    // MARK: Components

    /// Puts a component on a page, at `index` (the end when nil or past it).
    mutating func add(_ component: LayoutComponent, to pageID: String, at index: Int? = nil) throws {
        guard let p = pageIndex(pageID) else { throw LayoutError.noSuchPage(pageID) }
        guard pages[p].components.count < ComponentCatalog.maxPerPage,
              componentCount < ComponentCatalog.maxTotal else { throw LayoutError.full }
        if component.kind == .page && component.ref == pageID { throw LayoutError.notAllowed }
        let at = min(max(index ?? pages[p].components.count, 0), pages[p].components.count)
        pages[p].components.insert(ComponentCatalog.fixed(component), at: at)
        if component.kind == .section {
            for i in pages.indices { pages[i].dismissed.removeAll { $0 == component.what } }
        }
    }

    /// Takes an instance off its page. A built-in part with no instance left anywhere is kept as
    /// taken off on its own page, so it does not come back by itself.
    mutating func remove(_ componentID: String) throws {
        guard let at = locate(componentID) else { throw LayoutError.noSuchComponent(componentID) }
        let gone = pages[at.page].components.remove(at: at.index)
        guard gone.kind == .section,
              !pages.contains(where: { $0.components.contains { $0.what == gone.what } }),
              let home = ComponentCatalog.sectionHome(gone.ref).flatMap(pageIndex),
              !pages[home].dismissed.contains(gone.what) else { return }
        pages[home].dismissed.append(gone.what)
    }

    /// Moves an instance to `index` of a page (its own when `pageID` is nil); `index` counts the
    /// target's components without the one moving.
    mutating func move(_ componentID: String, to pageID: String? = nil, at index: Int? = nil) throws {
        guard let at = locate(componentID) else { throw LayoutError.noSuchComponent(componentID) }
        let target = pageID ?? pages[at.page].id
        guard let t = pageIndex(target) else { throw LayoutError.noSuchPage(target) }
        let moving = pages[at.page].components[at.index]
        if moving.kind == .page && moving.ref == target { throw LayoutError.notAllowed }
        if t != at.page && pages[t].components.count >= ComponentCatalog.maxPerPage { throw LayoutError.full }
        pages[at.page].components.remove(at: at.index)
        let end = pages[t].components.count
        pages[t].components.insert(moving, at: min(max(index ?? end, 0), end))
    }

    /// Changes one instance and clamps it; nothing else on the page moves or changes.
    mutating func update(_ componentID: String, _ change: (inout LayoutComponent) -> Void) throws {
        guard let at = locate(componentID) else { throw LayoutError.noSuchComponent(componentID) }
        var c = pages[at.page].components[at.index]
        change(&c)
        c.id = componentID
        pages[at.page].components[at.index] = ComponentCatalog.fixed(c)
    }

    mutating func resize(_ componentID: String, span: Int? = nil, height: ComponentHeight? = nil,
                         style: ComponentStyle? = nil, iconSize: IconSize? = nil, newline: Bool? = nil) throws {
        try update(componentID) { c in
            if let span { c.span = span }
            if let height { c.height = height }
            if let style { c.style = style }
            if let iconSize { c.iconSize = iconSize }
            if let newline { c.newline = newline }
        }
    }

    mutating func setHidden(_ componentID: String, _ hidden: Bool) throws {
        try update(componentID) { $0.hidden = hidden }
    }

    /// Sets one config key; nil or empty removes it.
    mutating func configure(_ componentID: String, _ key: String, _ value: String?) throws {
        try update(componentID) { c in
            if let value, !value.isEmpty { c.config[key] = value } else { c.config[key] = nil }
        }
    }

    /// A second instance right after the first: the same thing, size and config, its own id.
    @discardableResult
    mutating func duplicate(_ componentID: String) throws -> String {
        guard let at = locate(componentID) else { throw LayoutError.noSuchComponent(componentID) }
        guard pages[at.page].components.count < ComponentCatalog.maxPerPage,
              componentCount < ComponentCatalog.maxTotal else { throw LayoutError.full }
        var twin = pages[at.page].components[at.index]
        twin.id = LayoutID.component()
        pages[at.page].components.insert(twin, at: at.index + 1)
        return twin.id
    }

    // MARK: Pages

    @discardableResult
    mutating func createPage(title: String, icon: String = "") throws -> String {
        let name = String(title.trimmingCharacters(in: .whitespacesAndNewlines).prefix(ComponentCatalog.maxTitle))
        guard !name.isEmpty else { throw LayoutError.notAllowed }
        guard pages.count < ComponentCatalog.maxPages else { throw LayoutError.full }
        let id = LayoutID.page()
        pages.append(LayoutPage(id: id, kind: .custom, title: name, icon: icon))
        return id
    }

    mutating func renamePage(_ id: String, to title: String) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        let name = String(title.trimmingCharacters(in: .whitespacesAndNewlines).prefix(ComponentCatalog.maxTitle))
        guard pages[p].kind == .custom, !name.isEmpty else { throw LayoutError.notAllowed }
        pages[p].title = name
    }

    mutating func setIcon(_ id: String, _ icon: String) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        guard pages[p].kind == .custom else { throw LayoutError.notAllowed }
        pages[p].icon = icon
    }

    mutating func setDensity(_ id: String, _ density: PageDensity) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        pages[p].density = density
    }

    /// Deletes one of his pages and every link to it.
    mutating func deletePage(_ id: String) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        guard pages[p].kind == .custom else { throw LayoutError.notAllowed }
        pages.remove(at: p)
        for i in pages.indices {
            pages[i].components.removeAll { $0.kind == .page && $0.ref == id }
        }
    }

    /// Moves one of his pages to `index` among his pages; the built-in ones keep their places.
    mutating func movePage(_ id: String, to index: Int) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        guard pages[p].kind == .custom else { throw LayoutError.notAllowed }
        let moving = pages[p]
        var custom = customPages.filter { $0.id != id }
        custom.insert(moving, at: min(max(index, 0), custom.count))
        pages = pages.filter { $0.kind == .builtin } + custom
    }

    /// One page back to how it starts (his own page emptied); a built-in page's parts come home
    /// from wherever he put them.
    mutating func resetPage(_ id: String) throws {
        guard let p = pageIndex(id) else { throw LayoutError.noSuchPage(id) }
        if pages[p].kind == .custom {
            pages[p].components = []
            return
        }
        pages[p] = Self.builtinPage(id)
        let mine = Set(ComponentCatalog.sections[id] ?? [])
        for i in pages.indices where i != p {
            pages[i].components.removeAll { $0.kind == .section && mine.contains($0.ref) }
        }
    }

    // MARK: Whole document

    /// A document anyone can draw, the server's `clean`: the built-in pages first, his after;
    /// pages and refs this build does not know, duplicated ids and links to missing pages
    /// dropped, sizes clamped, caps kept. `devices` nil skips the device check.
    func sanitized(devices: Set<String>? = nil) -> LayoutDocument {
        var byID: [String: LayoutPage] = [:]
        var order: [String] = []
        for page in pages where byID[page.id] == nil {
            guard ComponentCatalog.builtinPages.contains(page.id) || LayoutID.isValid(page.id, prefixes: ["p_"])
            else { continue }
            byID[page.id] = page
            order.append(page.id)
        }
        let custom = Array(order.filter { !ComponentCatalog.builtinPages.contains($0) }
            .prefix(ComponentCatalog.maxPages - ComponentCatalog.builtinPages.count))
        let known = Set(custom)
        var ids = Set<String>()
        var budget = ComponentCatalog.maxTotal
        var out: [LayoutPage] = []
        for id in ComponentCatalog.builtinPages + custom {
            var page = byID[id] ?? Self.builtinPage(id)
            page.kind = ComponentCatalog.builtinPages.contains(id) ? .builtin : .custom
            var kept: [LayoutComponent] = []
            for var c in page.components where kept.count < ComponentCatalog.maxPerPage && budget > 0 {
                guard Self.refKnown(c, devices: devices, pages: known), !(c.kind == .page && c.ref == id)
                else { continue }
                if !LayoutID.isValid(c.id, prefixes: ["c_", "m_"]) || ids.contains(c.id) { c.id = LayoutID.component() }
                ids.insert(c.id)
                kept.append(ComponentCatalog.fixed(c))
                budget -= 1
            }
            page.components = kept
            if page.kind == .custom {
                page.dismissed = []
                if page.title.trimmingCharacters(in: .whitespaces).isEmpty { page.title = "…" }
            }
            out.append(page)
        }
        return LayoutDocument(version: Self.version, rev: max(0, rev), pages: out, canUndo: canUndo, canRedo: canRedo)
    }

    private static func refKnown(_ c: LayoutComponent, devices: Set<String>?, pages: Set<String>) -> Bool {
        switch c.kind {
        case .section: return ComponentCatalog.sectionHome(c.ref) != nil
        case .feature: return ComponentCatalog.features.contains(c.ref)
        case .device: return !c.ref.isEmpty && (devices?.contains(c.ref) ?? true)
        case .page: return pages.contains(c.ref)
        }
    }

    /// The ids of the pages that differ between two documents (a page added or gone counts).
    /// The store publishes these pages and no others.
    func changedPages(since old: LayoutDocument) -> Set<String> {
        var oldByID: [String: LayoutPage] = [:]
        for page in old.pages { oldByID[page.id] = page }
        var changed = Set<String>()
        for page in pages where oldByID[page.id] != page { changed.insert(page.id) }
        let now = Set(pages.map(\.id))
        for id in oldByID.keys where !now.contains(id) { changed.insert(id) }
        return changed
    }
}
