import SwiftUI

/// What the app knows about each feature shortcut beyond its key (`ComponentCatalog.features`):
/// whether he can see it, its icon and the screen it opens.
enum LayoutCatalog {
    /// A feature whose switch is off for him is neither shown nor offered; Home and the robot
    /// only once he has devices or a robot (what «اليوم» last read, `TodayView.reload`).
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
        case "home": return UserDefaults.standard.bool(forKey: TodayView.hasHomeKey)
        case "robot": return UserDefaults.standard.bool(forKey: TodayView.hasRobotKey)
        default: return ComponentCatalog.features.contains(feature)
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

/// A component's name and icon in his language: his own label first, else a part's or a
/// feature's name from the table, a device's label, a page's title.
enum LayoutText {
    @MainActor
    static func title(_ c: LayoutComponent, lang: LanguageManager, devices: [DeviceItem] = [],
                      doc: LayoutDocument? = nil) -> String {
        if let label = c.config["label"], !label.isEmpty { return label }
        switch c.kind {
        case .section: return lang.s("layout.section." + c.ref)
        case .feature: return lang.s("layout.feature." + c.ref)
        case .device: return devices.first { $0.name == c.ref }?.label ?? c.ref
        case .page: return (doc ?? LayoutStore.shared.doc).page(c.ref)?.title ?? lang.s("layout.page")
        }
    }

    @MainActor
    static func icon(_ c: LayoutComponent, devices: [DeviceItem] = [], doc: LayoutDocument? = nil) -> String {
        switch c.kind {
        case .section: return "rectangle.grid.1x2"
        case .feature: return LayoutCatalog.icon(c.ref)
        case .device: return devices.first { $0.name == c.ref }.map(DeviceTile.icon) ?? "switch.2"
        case .page:
            let icon = (doc ?? LayoutStore.shared.doc).page(c.ref)?.icon ?? ""
            return icon.isEmpty ? "square.grid.2x2" : icon
        }
    }
}

/// A shortcut's look: a tile (icon over name), an icon alone in a circle with its name under it,
/// a card (icon, name, arrow) or a row; each at its height class and icon size.
struct ShortcutFace: View {
    let title: String
    let icon: String
    let style: ComponentStyle
    let height: ComponentHeight
    let iconSize: IconSize

    private var glyph: CGFloat {
        switch iconSize {
        case .small: return 14
        case .medium: return 18
        case .large: return 26
        }
    }

    private var minHeight: CGFloat {
        switch height {
        case .compact: return 48
        case .regular: return 64
        case .large: return 112
        }
    }

    var body: some View {
        switch style {
        case .icon:
            VStack(spacing: 6) {
                Image(systemName: icon)
                    .scaledFont(glyph, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                    .frame(width: glyph * 2.4, height: glyph * 2.4)
                    .background(Circle().fill(Theme.Colors.card))
                name(12, weight: .medium)
            }
            .frame(maxWidth: .infinity, minHeight: minHeight)
        case .card, .row:
            HStack(spacing: Theme.Spacing.sm) {
                Image(systemName: icon)
                    .scaledFont(glyph, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                name(style == .card ? 16 : 14)
                Spacer(minLength: 0)
                Image(systemName: "chevron.forward")
                    .scaledFont(12, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            .padding(.horizontal, Theme.Spacing.md)
            .frame(maxWidth: .infinity, minHeight: style == .row ? min(minHeight, 52) : minHeight)
            .background(RoundedRectangle(cornerRadius: style == .row ? Theme.Radius.control : Theme.Radius.card,
                                         style: .continuous).fill(Theme.Colors.card))
        case .tile:
            VStack(spacing: 6) {
                Image(systemName: icon)
                    .scaledFont(glyph, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                name(14)
            }
            .frame(maxWidth: .infinity, minHeight: minHeight)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
        }
    }

    private func name(_ size: CGFloat, weight: Font.Weight = .semibold) -> some View {
        Text(title)
            .scaledFont(size, weight: weight, design: .rounded)
            .foregroundColor(Theme.Colors.primaryText)
            .lineLimit(1)
            .minimumScaleFactor(0.7)
    }
}

/// A part of another built-in page placed here: drawn by that page's own code, embedded, so the
/// part works the same wherever he puts it (`UI_CUSTOMIZATION.md` 1.5).
struct ForeignPart: View {
    let key: String

    var body: some View {
        switch ComponentCatalog.sectionHome(key) ?? "" {
        case "today": TodayView(only: key)
        case "home": ControlView(only: key)
        default: EmptyView()
        }
    }
}
