import SwiftUI

/// What can go on a screen, as the server knows it (`features/screen_layout.py`: `SECTIONS`,
/// `FEATURES`; `tests/test_app_screen_layout.py` keeps the two lists the same).
enum LayoutCatalog {
    static let sections: [String: [String]] = [
        "today": ["sandy_line", "waiting", "up_next", "rest_of_day", "anytime", "habits", "places", "spent"],
        "home": ["devices", "timers", "robot", "scenes", "boards"],
    ]

    static let features: [String] = [
        "focus", "focus_history", "home", "robot", "weather", "photos", "reminders", "expenses",
        "tasks", "people", "skills", "rules", "suggestions", "idle", "browser", "listen", "tables",
        "persona",
    ]

    /// A feature whose switch is off for him is neither shown nor offered.
    @MainActor
    static func available(_ feature: String, _ state: AppState) -> Bool {
        switch feature {
        case "tasks": return state.showsTasks
        case "skills": return state.showsSkills
        case "rules": return state.showsRules
        case "suggestions": return state.showsSuggestions
        case "people": return state.showsPeople
        case "idle": return state.showsIdle
        case "browser": return state.showsBrowser
        case "listen": return state.showsListen
        case "tables": return state.showsTables
        default: return features.contains(feature)
        }
    }

    static func icon(_ feature: String) -> String {
        switch feature {
        case "focus": return "target"
        case "focus_history": return "chart.bar"
        case "home": return "house"
        case "robot": return "face.smiling"
        case "weather": return "cloud.sun"
        case "photos": return "photo.on.rectangle"
        case "reminders": return "bell"
        case "expenses": return "creditcard"
        case "tasks": return "checklist"
        case "people": return "person.2"
        case "skills": return "book.pages"
        case "rules": return "text.badge.checkmark"
        case "suggestions": return "lightbulb"
        case "idle": return "sparkles"
        case "browser": return "safari"
        case "listen": return "ear"
        case "tables": return "tablecells"
        case "persona": return "theatermasks"
        default: return "square.grid.2x2"
        }
    }

    /// The screen a feature's shortcut opens.
    @MainActor @ViewBuilder
    static func destination(_ feature: String) -> some View {
        switch feature {
        case "focus": FocusView()
        case "focus_history": FocusHistoryView()
        case "home": ControlView()
        case "robot": RobotView()
        case "weather": WeatherView()
        case "photos": PhotosView()
        case "reminders": SchedulesView()
        case "expenses": LogView(kind: "expense")
        case "tasks": ScheduledTasksView()
        case "people": PeopleView()
        case "skills": SkillsView()
        case "rules": RulesView()
        case "suggestions": SuggestionsView()
        case "idle": IdleView()
        case "browser": BrowserView()
        case "listen": ListenView()
        case "tables": TablesIndexView()
        case "persona": PersonaView()
        default: EmptyView()
        }
    }
}

/// One item of a screen: one of its own sections, a feature's shortcut, or one of his devices.
enum LayoutItem: Hashable {
    case section(String)
    case feature(String)
    case device(String)

    init?(_ raw: String) {
        let parts = raw.split(separator: ":", maxSplits: 1).map(String.init)
        guard parts.count == 2, !parts[1].isEmpty else { return nil }
        switch parts[0] {
        case "section": self = .section(parts[1])
        case "feature": self = .feature(parts[1])
        case "device": self = .device(parts[1])
        default: return nil
        }
    }

    var raw: String {
        switch self {
        case .section(let key): return "section:" + key
        case .feature(let key): return "feature:" + key
        case .device(let name): return "device:" + name
        }
    }
}

/// A screen drawn in his order: a section alone, shortcuts side by side, devices as their squares.
enum LayoutBlock: Identifiable {
    case section(String)
    case features([String])
    case devices([String])

    var id: String {
        switch self {
        case .section(let key): return "s:" + key
        case .features(let keys): return "f:" + keys.joined(separator: ",")
        case .devices(let names): return "d:" + names.joined(separator: ",")
        }
    }

    /// Items next to each other of the same kind go together: shortcuts three a row, devices
    /// two a row (`DeviceTile.rows`).
    static func of(_ items: [LayoutItem]) -> [LayoutBlock] {
        var out: [LayoutBlock] = []
        for item in items {
            switch (item, out.last) {
            case (.section(let key), _):
                out.append(.section(key))
            case (.feature(let key), .features(let keys)?) where keys.count < 3:
                out[out.count - 1] = .features(keys + [key])
            case (.feature(let key), _):
                out.append(.features([key]))
            case (.device(let name), .devices(let names)?):
                out[out.count - 1] = .devices(names + [name])
            case (.device(let name), _):
                out.append(.devices([name]))
            }
        }
        return out
    }
}

/// One screen's arrangement (`APIClient+Layout`). It opens on the copy last saved on the phone,
/// then the server's; an edit shows at once and the server's answer is what stays.
@MainActor
final class ScreenLayoutStore: LoadableStore {
    let screen: String
    @Published private(set) var layout: ScreenLayout

    init(screen: String) {
        self.screen = screen
        layout = ScreenLayout(screen: screen, items: (LayoutCatalog.sections[screen] ?? []).map { "section:" + $0 })
        super.init()
    }

    private var cacheKey: String { "layout." + screen }

    var items: [LayoutItem] { layout.items.compactMap(LayoutItem.init) }

    /// The screen's items with what he cannot see left out: a feature whose switch is off.
    func shown(_ state: AppState) -> [LayoutItem] {
        items.filter { item in
            if case .feature(let key) = item { return LayoutCatalog.available(key, state) }
            return true
        }
    }

    /// The devices he put on this screen by themselves (the «devices» section leaves them out).
    var placedDevices: Set<String> {
        Set(items.compactMap { item in
            if case .device(let name) = item { return name }
            return nil
        })
    }

    func load(api: APIClient) async {
        restoreSnapshot(ScreenLayout.self, key: cacheKey, api: api) { layout = $0 }
        let gen = beginLoad()
        defer { endLoad(gen) }
        do {
            let got = try await api.screenLayout(screen)
            guard isCurrentLoad(gen), inItsSession else { return }
            layout = got
            saveSnapshot(got, key: cacheKey, api: api)
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("layout.loadFailed") }
        }
    }

    func save(api: APIClient, items: [String], hidden: [String]) async {
        let before = layout
        layout = ScreenLayout(screen: screen, items: items, hidden: hidden, arranged: true)
        do {
            let got = try await api.saveScreenLayout(screen, items: items, hidden: hidden)
            layout = got
            saveSnapshot(got, key: cacheKey, api: api)
        } catch {
            layout = before
            notify("layout.saveFailed")
        }
    }

    func reset(api: APIClient) async {
        do {
            let got = try await api.resetScreenLayout(screen)
            layout = got
            saveSnapshot(got, key: cacheKey, api: api)
        } catch {
            notify("layout.saveFailed")
        }
    }
}

extension Notification.Name {
    /// The server's silent push `{"sync": "layout"}`: a screen was arranged by talk or on
    /// another phone, so an open screen reads its arrangement again.
    static let sandyLayoutChanged = Notification.Name("sandyLayoutChanged")
}
