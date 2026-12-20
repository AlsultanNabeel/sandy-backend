import Foundation

/// What can go on a page and what each kind of component may take. Mirrors the server's
/// `features/screen_layout.py` (`BUILTIN`, `SECTIONS`, `FEATURES`, `STARTER`, `CAPS`);
/// `tests/test_app_screen_layout.py` keeps the two the same.
enum ComponentCatalog {
    static let builtinPages: [String] = ["today", "home", "life"]

    /// Each built-in page's own parts, in the order the page had them.
    static let sections: [String: [String]] = [
        "today": ["sandy_line", "waiting", "up_next", "rest_of_day", "anytime", "habits", "spent"],
        "home": ["devices", "timers", "robot", "scenes", "boards"],
        "life": [],
    ]

    static let features: [String] = [
        "focus", "focus_history", "home", "robot", "weather", "photos", "reminders", "expenses",
        "tasks", "people", "skills", "rules", "suggestions", "idle", "browser", "listen", "tables",
        "persona",
    ]

    /// Shortcuts a built-in page starts with, after its parts.
    static let starter: [String: [String]] = [
        "today": ["focus", "home", "robot"],
        "home": [],
        "life": [],
    ]

    static let columns = 12

    // Safety caps, not product limits (the server's are the same).
    static let maxPages = 30
    static let maxPerPage = 120
    static let maxTotal = 600
    static let maxTitle = 40

    struct Caps: Equatable, Sendable {
        let minSpan: Int
        let maxSpan: Int
        /// 0 for a device: its own width, decided where its buttons are known.
        let defaultSpan: Int
        /// The first is the default.
        let heights: [ComponentHeight]
        let styles: [ComponentStyle]
        let hasIcon: Bool
    }

    static func caps(_ kind: ComponentKind) -> Caps {
        switch kind {
        case .section:
            return Caps(minSpan: 6, maxSpan: 12, defaultSpan: 12, heights: [.regular], styles: [.tile], hasIcon: false)
        case .feature:
            return Caps(minSpan: 3, maxSpan: 12, defaultSpan: 4, heights: [.regular, .compact, .large],
                        styles: [.tile, .icon, .card, .row], hasIcon: true)
        case .device:
            return Caps(minSpan: 4, maxSpan: 12, defaultSpan: 0, heights: [.regular, .large],
                        styles: [.tile, .row], hasIcon: true)
        case .page:
            return Caps(minSpan: 3, maxSpan: 12, defaultSpan: 6, heights: [.regular, .compact, .large],
                        styles: [.tile, .icon, .card, .row], hasIcon: true)
        }
    }

    /// The widths offered in the editor, each a fraction of the row.
    static func spans(_ kind: ComponentKind) -> [Int] {
        let caps = caps(kind)
        return [3, 4, 6, 8, 9, 12].filter { $0 >= caps.minSpan && $0 <= caps.maxSpan }
    }

    /// The built-in page whose part a section is.
    static func sectionHome(_ key: String) -> String? {
        sections.first { $0.value.contains(key) }?.key
    }

    /// A component inside what its kind may take: span clamped, a height or style it may not
    /// have back to its default, config cut to the keys it may have.
    static func fixed(_ component: LayoutComponent) -> LayoutComponent {
        var c = component
        let caps = caps(c.kind)
        if !(c.span == 0 && caps.defaultSpan == 0) {
            let wanted = c.span == 0 ? (caps.defaultSpan == 0 ? caps.minSpan : caps.defaultSpan) : c.span
            c.span = min(caps.maxSpan, max(caps.minSpan, wanted))
        }
        if !caps.heights.contains(c.height) { c.height = caps.heights[0] }
        if !caps.styles.contains(c.style) { c.style = caps.styles[0] }
        var config: [String: String] = [:]
        if let label = c.config["label"]?.trimmingCharacters(in: .whitespacesAndNewlines), !label.isEmpty {
            config["label"] = String(label.prefix(maxTitle))
        }
        if c.kind == .device, c.config["controls"] == "main" { config["controls"] = "main" }
        c.config = config
        return c
    }

    /// A new component of its kind's default size.
    static func make(_ kind: ComponentKind, _ ref: String, id: String = LayoutID.component()) -> LayoutComponent {
        let caps = caps(kind)
        return LayoutComponent(id: id, kind: kind, ref: ref, span: caps.defaultSpan,
                               height: caps.heights[0], style: caps.styles[0])
    }
}

/// Ids made once and never changed: `c_` for a component, `p_` for his page, then ten
/// lowercase hex characters, the server's own shape.
enum LayoutID {
    static func component() -> String { "c_" + random() }
    static func page() -> String { "p_" + random() }

    private static func random() -> String {
        String(UUID().uuidString.lowercased().filter { $0 != "-" }.prefix(10))
    }

    static func isValid(_ id: String, prefixes: [String]) -> Bool {
        guard id.count > 2, id.count <= 26, prefixes.contains(String(id.prefix(2))) else { return false }
        return id.dropFirst(2).allSatisfy { ($0 >= "a" && $0 <= "z") || ($0 >= "0" && $0 <= "9") || $0 == "_" }
    }
}
