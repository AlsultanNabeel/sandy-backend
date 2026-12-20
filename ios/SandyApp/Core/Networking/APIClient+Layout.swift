import Foundation

/// His pages and their components (`GET/PUT /api/layout`, server `features/screen_layout.py`,
/// `UI_CUSTOMIZATION.md`). A save names the revision it began from; a 409 means the layout
/// changed elsewhere (talk, another phone) and the store reads it again.
private struct LayoutSave: Encodable {
    let doc: LayoutDocument
    let base_rev: Int
}

extension APIClient {
    func layout() async throws -> LayoutDocument {
        try await fetch("/api/layout")
    }

    func saveLayout(_ doc: LayoutDocument) async throws -> LayoutDocument {
        try await fetch("/api/layout", method: "PUT", body: LayoutSave(doc: doc, base_rev: doc.rev))
    }
}
