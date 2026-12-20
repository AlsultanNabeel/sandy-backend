import Foundation

/// How he arranged a screen (`GET/POST/DELETE /api/layout/<screen>`, `features/screen_layout.py`):
/// its items in his order, each `section:`, `feature:` or `device:` and a key, and the screen's
/// own sections he took off. Sandy changes the same arrangement from talk (`screen_layout`).
struct ScreenLayout: Codable, Equatable {
    let screen: String
    var items: [String]
    var hidden: [String]
    var arranged: Bool

    init(screen: String, items: [String], hidden: [String] = [], arranged: Bool = false) {
        self.screen = screen
        self.items = items
        self.hidden = hidden
        self.arranged = arranged
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        screen = try c.decodeIfPresent(String.self, forKey: .screen) ?? ""
        items = try c.decodeIfPresent([String].self, forKey: .items) ?? []
        hidden = try c.decodeIfPresent([String].self, forKey: .hidden) ?? []
        arranged = try c.decodeIfPresent(Bool.self, forKey: .arranged) ?? false
    }
}

private struct LayoutSave: Encodable {
    let items: [String]
    let hidden: [String]
}

extension APIClient {
    func screenLayout(_ screen: String) async throws -> ScreenLayout {
        try await fetch("/api/layout/\(screen)")
    }

    func saveScreenLayout(_ screen: String, items: [String], hidden: [String]) async throws -> ScreenLayout {
        try await fetch("/api/layout/\(screen)", method: "POST", body: LayoutSave(items: items, hidden: hidden))
    }

    func resetScreenLayout(_ screen: String) async throws -> ScreenLayout {
        try await fetch("/api/layout/\(screen)", method: "DELETE")
    }
}
