import Foundation

// The customization engine's model (`UI_CUSTOMIZATION.md`, server `features/screen_layout.py`).
//
// Everything in this folder is Foundation only: the same files compile into the app and into the
// `SandyLayoutEngine` package (`ios/Package.swift`), whose tests CI runs on macOS. No view, store
// or network code belongs here.

/// What a component is. A section is a part one of the built-in pages draws (its key unique
/// across pages), a feature a shortcut to one of Sandy's features, a device one of his devices
/// with its controls, a page a link to one of his own pages.
enum ComponentKind: String, Codable, CaseIterable, Sendable {
    case section, feature, device, page
}

enum ComponentHeight: String, Codable, CaseIterable, Sendable {
    case compact, regular, large
}

enum ComponentStyle: String, Codable, CaseIterable, Sendable {
    case tile, icon, card, row
}

enum IconSize: String, Codable, CaseIterable, Sendable {
    case small, medium, large
}

enum PageDensity: String, Codable, CaseIterable, Sendable {
    case comfortable, compact
}

/// One instance on a page. The same feature or device can be on a page twice, each instance
/// with its own id and size; the id never changes once made, and SwiftUI's identity in the
/// canvas is that id.
struct LayoutComponent: Codable, Equatable, Hashable, Identifiable, Sendable {
    var id: String
    var kind: ComponentKind
    var ref: String
    /// Columns of the 12-column grid. 0 for a device is "its own width" (`ComponentCatalog`).
    var span: Int
    var height: ComponentHeight
    var style: ComponentStyle
    var iconSize: IconSize
    var hidden: Bool
    /// Starts a new row, so a small component can sit alone at the start of one.
    var newline: Bool
    /// `label` (his own name for it), `controls` (`main` for a device's main buttons only).
    var config: [String: String]

    enum CodingKeys: String, CodingKey {
        case id, kind, ref, span, height, style, hidden, newline, config
        case iconSize = "icon_size"
    }

    init(id: String, kind: ComponentKind, ref: String, span: Int, height: ComponentHeight = .regular,
         style: ComponentStyle = .tile, iconSize: IconSize = .medium, hidden: Bool = false,
         newline: Bool = false, config: [String: String] = [:]) {
        self.id = id
        self.kind = kind
        self.ref = ref
        self.span = span
        self.height = height
        self.style = style
        self.iconSize = iconSize
        self.hidden = hidden
        self.newline = newline
        self.config = config
    }

    /// Lenient: a value this build does not know falls back to the kind's default, and an
    /// unknown kind fails only this component (`LossyList`), never the page.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        let kind = try c.decode(ComponentKind.self, forKey: .kind)
        self.kind = kind
        ref = try c.decodeIfPresent(String.self, forKey: .ref) ?? ""
        let caps = ComponentCatalog.caps(kind)
        span = (try? c.decodeIfPresent(Int.self, forKey: .span)) ?? caps.defaultSpan
        height = (try? c.decodeIfPresent(ComponentHeight.self, forKey: .height)) ?? caps.heights[0]
        style = (try? c.decodeIfPresent(ComponentStyle.self, forKey: .style)) ?? caps.styles[0]
        iconSize = (try? c.decodeIfPresent(IconSize.self, forKey: .iconSize)) ?? .medium
        hidden = (try? c.decodeIfPresent(Bool.self, forKey: .hidden)) ?? false
        newline = (try? c.decodeIfPresent(Bool.self, forKey: .newline)) ?? false
        config = (try? c.decodeIfPresent([String: String].self, forKey: .config)) ?? [:]
    }

    /// `kind:ref`, what the component is regardless of which instance.
    var what: String { kind.rawValue + ":" + ref }
}

enum PageKind: String, Codable, Sendable {
    case builtin, custom
}

struct LayoutPage: Codable, Equatable, Identifiable, Sendable {
    var id: String
    var kind: PageKind
    var title: String
    var icon: String
    var density: PageDensity
    /// Built-in parts of this page he took off, as `section:<key>`, so a part a newer app adds
    /// still shows and a removed one never comes back by itself.
    var dismissed: [String]
    var components: [LayoutComponent]

    enum CodingKeys: String, CodingKey {
        case id, kind, title, icon, density, dismissed, components
    }

    init(id: String, kind: PageKind, title: String = "", icon: String = "",
         density: PageDensity = .comfortable, dismissed: [String] = [], components: [LayoutComponent] = []) {
        self.id = id
        self.kind = kind
        self.title = title
        self.icon = icon
        self.density = density
        self.dismissed = dismissed
        self.components = components
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let id = try c.decode(String.self, forKey: .id)
        self.id = id
        kind = (try? c.decodeIfPresent(PageKind.self, forKey: .kind))
            ?? (ComponentCatalog.builtinPages.contains(id) ? .builtin : .custom)
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? ""
        icon = (try? c.decodeIfPresent(String.self, forKey: .icon)) ?? ""
        density = (try? c.decodeIfPresent(PageDensity.self, forKey: .density)) ?? .comfortable
        dismissed = (try? c.decodeIfPresent([String].self, forKey: .dismissed)) ?? []
        components = (try? c.decodeIfPresent(LossyList<LayoutComponent>.self, forKey: .components))?.values ?? []
    }

    /// What is drawn: the components he has not hidden.
    var visible: [LayoutComponent] { components.filter { !$0.hidden } }
}

/// His whole arrangement, schema `version` 2, as the server keeps it (`GET /api/layout`).
struct LayoutDocument: Codable, Equatable, Sendable {
    static let version = 2

    var version: Int
    /// The server's revision; a save names the one it began from.
    var rev: Int
    var pages: [LayoutPage]
    /// Whether the server keeps a change to undo or redo (talk steps through it, `screen_layout`).
    var canUndo: Bool
    var canRedo: Bool

    enum CodingKeys: String, CodingKey {
        case version, rev, pages
        case canUndo = "can_undo"
        case canRedo = "can_redo"
    }

    init(version: Int = LayoutDocument.version, rev: Int = 0, pages: [LayoutPage],
         canUndo: Bool = false, canRedo: Bool = false) {
        self.version = version
        self.rev = rev
        self.pages = pages
        self.canUndo = canUndo
        self.canRedo = canRedo
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = (try? c.decodeIfPresent(Int.self, forKey: .version)) ?? Self.version
        rev = (try? c.decodeIfPresent(Int.self, forKey: .rev)) ?? 0
        pages = (try? c.decodeIfPresent(LossyList<LayoutPage>.self, forKey: .pages))?.values ?? []
        canUndo = (try? c.decodeIfPresent(Bool.self, forKey: .canUndo)) ?? false
        canRedo = (try? c.decodeIfPresent(Bool.self, forKey: .canRedo)) ?? false
    }

    func page(_ id: String) -> LayoutPage? { pages.first { $0.id == id } }

    /// His own pages, in his order.
    var customPages: [LayoutPage] { pages.filter { $0.kind == .custom } }
}

/// An array decoded element by element: an element this build cannot read is left out, the
/// rest kept. A newer server's component kind must not empty a page on an older phone.
struct LossyList<Element: Decodable>: Decodable {
    let values: [Element]

    /// Reads nothing and always succeeds, so the container moves past an element it could not
    /// decode (a failed decode does not move it, and the loop would never end).
    private struct Skip: Decodable {
        init(from decoder: Decoder) throws {}
    }

    init(from decoder: Decoder) throws {
        var c = try decoder.unkeyedContainer()
        var out: [Element] = []
        while !c.isAtEnd {
            if let value = try? c.decode(Element.self) {
                out.append(value)
            } else if (try? c.decode(Skip.self)) == nil {
                break
            }
        }
        values = out
    }
}
