import SwiftUI
import UIKit

/// The one look of the bars. At the top: nothing behind them until the screen is scrolled, the title
/// in her letters, large where it leads the screen, and the way back with the name of the screen
/// before. At the bottom: the four tabs, each named.
enum NavigationLook {
    @MainActor
    static func set() {
        let look = UINavigationBarAppearance()
        look.configureWithTransparentBackground()
        look.titleTextAttributes = words(17, .semibold, .headline)
        look.largeTitleTextAttributes = words(30, .bold, .largeTitle)
        // It starts where the screen's own words do; the bar's margin is narrower.
        let start = NSMutableParagraphStyle()
        start.firstLineHeadIndent = Theme.Spacing.lg - 16
        look.largeTitleTextAttributes[.paragraphStyle] = start
        let back = UIBarButtonItemAppearance(style: .plain)
        back.normal.titleTextAttributes = words(17, .regular, .body, Theme.Colors.ice)
        look.backButtonAppearance = back

        let scrolled = look.copy()
        scrolled.backgroundColor = UIColor(Theme.Colors.home).withAlphaComponent(0.92)

        let bar = UINavigationBar.appearance()
        bar.scrollEdgeAppearance = look
        bar.standardAppearance = scrolled
        bar.compactAppearance = scrolled
        bar.tintColor = UIColor(Theme.Colors.ice)

        // The search under a title: one of her fields.
        let search = UITextField.appearance(whenContainedInInstancesOf: [UISearchBar.self])
        search.backgroundColor = UIColor(Theme.Colors.surface1)
        search.textColor = UIColor(Theme.Colors.text)

        let tabs = UITabBarAppearance()
        tabs.configureWithOpaqueBackground()
        tabs.backgroundColor = UIColor(Theme.Colors.bar)
        tabs.shadowColor = UIColor(Theme.Colors.line)
        for item in [tabs.stackedLayoutAppearance, tabs.inlineLayoutAppearance, tabs.compactInlineLayoutAppearance] {
            item.normal.iconColor = UIColor(Theme.Colors.quiet)
            item.normal.titleTextAttributes = words(12, .regular, .caption2, Theme.Colors.quiet)
            item.selected.iconColor = UIColor(Theme.Colors.rim)
            item.selected.titleTextAttributes = words(12, .semibold, .caption2)
        }
        UITabBar.appearance().standardAppearance = tabs
        UITabBar.appearance().scrollEdgeAppearance = tabs
    }

    @MainActor
    private static func words(_ size: CGFloat, _ face: Theme.Typography.Face, _ style: UIFont.TextStyle,
                              _ colour: Color = Theme.Colors.eye) -> [NSAttributedString.Key: Any] {
        [.font: uiFont(size, face, style), .foregroundColor: UIColor(colour)]
    }

    /// Her letters for UIKit, following the text size; the system's own if the file is missing.
    static func uiFont(_ size: CGFloat, _ face: Theme.Typography.Face, _ style: UIFont.TextStyle) -> UIFont {
        let font = UIFont(name: face.rawValue, size: size) ?? .systemFont(ofSize: size)
        return UIFontMetrics(forTextStyle: style).scaledFont(for: font)
    }
}
