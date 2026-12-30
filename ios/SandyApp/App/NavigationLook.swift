import SwiftUI
import UIKit

/// The one look of every navigation bar: nothing behind it, a bare arrow back, and the screen's
/// title in her letters, large where it leads the screen.
enum NavigationLook {
    @MainActor
    static func set() {
        let look = UINavigationBarAppearance()
        look.configureWithTransparentBackground()
        look.titleTextAttributes = words(17, .semibold, .headline)
        look.largeTitleTextAttributes = words(32, .bold, .largeTitle)
        // It starts where the screen's own words do; the bar's margin is narrower.
        let start = NSMutableParagraphStyle()
        start.firstLineHeadIndent = Theme.Spacing.lg - 16
        look.largeTitleTextAttributes[.paragraphStyle] = start
        // The arrow alone: the name of the screen before says nothing new.
        let back = UIBarButtonItemAppearance(style: .plain)
        back.normal.titleTextAttributes = [.foregroundColor: UIColor.clear, .font: UIFont.systemFont(ofSize: 0.1)]
        back.highlighted.titleTextAttributes = back.normal.titleTextAttributes
        look.backButtonAppearance = back

        let scrolled = look.copy()
        scrolled.backgroundColor = UIColor(Theme.Colors.home).withAlphaComponent(0.92)

        let bar = UINavigationBar.appearance()
        bar.scrollEdgeAppearance = look
        bar.standardAppearance = scrolled
        bar.compactAppearance = scrolled
        bar.tintColor = UIColor(Theme.Colors.ice)
    }

    @MainActor
    private static func words(_ size: CGFloat, _ face: Theme.Typography.Face,
                              _ style: UIFont.TextStyle) -> [NSAttributedString.Key: Any] {
        [.font: uiFont(size, face, style), .foregroundColor: UIColor(Theme.Colors.eye)]
    }

    /// Her letters for UIKit, following the text size; the system's own if the file is missing.
    static func uiFont(_ size: CGFloat, _ face: Theme.Typography.Face, _ style: UIFont.TextStyle) -> UIFont {
        let font = UIFont(name: face.rawValue, size: size) ?? .systemFont(ofSize: size)
        return UIFontMetrics(forTextStyle: style).scaledFont(for: font)
    }
}
