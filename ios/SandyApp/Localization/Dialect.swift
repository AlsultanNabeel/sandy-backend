import Foundation

/// The Arabic the app speaks. One choice for everything: the screens, the notifications, the
/// widgets, the share sheet and Siri here, and her talk, the calls and the robot on the server,
/// which keeps it (`/api/persona`) and names it on every answer (`APIClient.followDialect`).
///
/// The app's tables (`L10n+<Area>.swift`) are Palestinian. A dialect's file
/// (`Resources/dialects/dialect-<key>.json`) holds only what it says otherwise; the rest, and
/// what is legal or about consent, is said as the tables have it.
///
/// Shared with the widget and the share extension, which read the choice from the app group.
enum Dialect: String, CaseIterable {
    case palestinian, levantine, egyptian, gulf, maghrebi

    private static let store = UserDefaults(suiteName: "group.com.sandy.app")
    private static let storeKey = "app_dialect"

    /// The chosen one, readable from any thread.
    static var current: Dialect {
        get { store?.string(forKey: storeKey).flatMap(Dialect.init(rawValue:)) ?? .palestinian }
        set { store?.set(newValue.rawValue, forKey: storeKey) }
    }

    /// What a dialect says otherwise: `texts` and `lists` by the tables' keys, and `said` by the
    /// Palestinian sentence itself, for what is said outside the tables (`said(_:_:_:)`).
    struct Words: Decodable {
        var texts: [String: String] = [:]
        var lists: [String: [String]] = [:]
        var said: [String: String] = [:]
    }

    private static let lock = NSLock()
    private static var read: [Dialect: Words] = [:]

    var words: Words {
        Self.lock.lock()
        defer { Self.lock.unlock() }
        if let kept = Self.read[self] { return kept }
        let found = Bundle.main.url(forResource: "dialect-\(rawValue)", withExtension: "json")
            .flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode(Words.self, from: $0) } ?? Words()
        Self.read[self] = found
        return found
    }
}

/// A sentence of the widgets, the share sheet or Siri, written where it is said: its Arabic in
/// the chosen dialect, or its English. `%@` takes each of `parts`.
func said(_ arabic: Bool, _ ar: String, _ en: String, _ parts: [String]) -> String {
    let text = arabic ? Dialect.current.words.said[ar] ?? ar : en
    return parts.isEmpty ? text : String(format: text, arguments: parts)
}

func said(_ arabic: Bool, _ ar: String, _ en: String, _ parts: String...) -> String {
    said(arabic, ar, en, parts)
}
