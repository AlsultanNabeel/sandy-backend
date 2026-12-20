import Foundation

/// One row of a page: components side by side, their spans adding up to 12 at most.
struct PackedRow: Equatable, Identifiable {
    let items: [LayoutComponent]
    /// The spans as drawn (a device's own width resolved).
    let spans: [Int]

    var id: String { items.first?.id ?? "" }
}

/// Rows from a page's components, in their order, with no geometry: a component goes on the
/// current row while it fits in the 12 columns and is not marked to start a new row. A row
/// that is not full keeps the rest empty, so one component's size never stretches another.
/// Linear in the number of components.
enum GridPacker {
    /// `span` resolves a component's width (a device's 0 to its own width); it is clamped to
    /// 1...12 here as well, so a bad value can never make a row overflow.
    static func rows(_ components: [LayoutComponent], span: (LayoutComponent) -> Int) -> [PackedRow] {
        var rows: [PackedRow] = []
        var items: [LayoutComponent] = []
        var spans: [Int] = []
        var used = 0
        for c in components {
            let width = min(ComponentCatalog.columns, max(1, span(c)))
            if !items.isEmpty && (c.newline || used + width > ComponentCatalog.columns) {
                rows.append(PackedRow(items: items, spans: spans))
                items = []
                spans = []
                used = 0
            }
            items.append(c)
            spans.append(width)
            used += width
        }
        if !items.isEmpty { rows.append(PackedRow(items: items, spans: spans)) }
        return rows
    }

    /// The width a component is drawn at, with a device's own width given.
    static func resolved(_ c: LayoutComponent, deviceWide: (String) -> Bool) -> Int {
        if c.kind == .device && c.span == 0 { return deviceWide(c.ref) ? ComponentCatalog.columns : 6 }
        return c.span == 0 ? ComponentCatalog.caps(c.kind).defaultSpan : c.span
    }
}
