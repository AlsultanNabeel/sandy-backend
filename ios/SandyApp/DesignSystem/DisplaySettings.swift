import SwiftUI

/// «العرض» in the settings: text size and element size on top of the device's own. Saved on the
/// device and applied at once: the spacing and icon sizes read `elementScale`, so every view that
/// uses them redraws when it moves; text follows `textStep` through the Dynamic Type size.
@Observable
final class DisplaySettings {
    static let shared = DisplaySettings()

    /// Steps of the device's text size, up or down (−2 … +4).
    var textStep: Int { didSet { save() } }
    /// Buttons, cards and gaps: 0.85 … 1.3 of the design.
    var elementScale: Double { didSet { save() } }

    static let textSteps = -2...4
    static let elementRange = 0.85...1.3

    private init() {
        let d = UserDefaults.standard
        textStep = d.object(forKey: "display.textStep") as? Int ?? 0
        elementScale = d.object(forKey: "display.elementScale") as? Double ?? 1
    }

    private func save() {
        let d = UserDefaults.standard
        d.set(textStep, forKey: "display.textStep")
        d.set(elementScale, forKey: "display.elementScale")
    }

    /// The device's text size moved by `textStep`, kept at sizes the layouts were built for.
    func textSize(from device: DynamicTypeSize) -> DynamicTypeSize {
        let all = DynamicTypeSize.allCases
        let maxIndex = all.firstIndex(of: .accessibility3) ?? all.count - 1
        let start = all.firstIndex(of: device) ?? all.firstIndex(of: .large) ?? 3
        return all[min(max(start + textStep, 0), maxIndex)]
    }
}

/// The identity and the display settings for everything under it (the app's root): her dark home,
/// her letters, her ice blue on what can be tapped and her body's blue on what is switched on.
private struct SandyEnvironment: ViewModifier {
    @Environment(\.dynamicTypeSize) private var deviceSize
    private var display = DisplaySettings.shared

    func body(content: Content) -> some View {
        content
            .font(Theme.Typography.body)
            .tint(Theme.Colors.ice)
            .toggleStyle(SwitchToggleStyle(tint: Theme.Colors.body))
            .dynamicTypeSize(display.textSize(from: deviceSize))
            .preferredColorScheme(.dark)
    }
}

extension View {
    func sandyLook() -> some View { modifier(SandyEnvironment()) }
}

// MARK: - Sizes that follow the element size

extension Theme {
    enum Spacing {
        private static var k: CGFloat { DisplaySettings.shared.elementScale }
        static var xs: CGFloat { 4 * k }
        static var sm: CGFloat { 8 * k }
        /// Between tiles, and between a group's name and its card.
        static var gap: CGFloat { 12 * k }
        static var md: CGFloat { 16 * k }
        /// A screen's side margin.
        static var lg: CGFloat { 20 * k }
        /// Between the groups of a screen.
        static var xl: CGFloat { 32 * k }
        static var xxl: CGFloat { 48 * k }
    }

    /// The point sizes of symbols.
    enum Icon {
        private static var k: CGFloat { DisplaySettings.shared.elementScale }
        static var sm: CGFloat { 15 * k }   // inside a button or beside small words
        static var md: CGFloat { 20 * k }   // a row, a corner of the screen
        static var lg: CGFloat { 24 * k }   // one that leads
        static var xl: CGFloat { 40 * k }   // an empty screen's
    }
}

/// A symbol's size, growing with the reader's text size (the device's, moved by the app's own step).
private struct SymbolSize: ViewModifier {
    @Environment(\.dynamicTypeSize) private var size
    let points: CGFloat
    let weight: Font.Weight

    func body(content: Content) -> some View {
        let traits = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(size))
        let scaled = UIFontMetrics(forTextStyle: .body).scaledValue(for: points, compatibleWith: traits)
        content.font(.system(size: scaled, weight: weight))
    }
}

extension View {
    /// The size of an SF Symbol; words use `Theme.Typography`.
    func symbol(_ points: CGFloat, weight: Font.Weight = .medium) -> some View {
        modifier(SymbolSize(points: points, weight: weight))
    }
}

// MARK: - Motion

extension Animation {
    /// The app's one spring, soft as her own moves.
    static let sandy = Animation.spring(response: 0.5, dampingFraction: 0.85)

    /// Nothing moves when the device asks for reduced motion; the change still happens.
    var reduced: Animation? {
        UIAccessibility.isReduceMotionEnabled ? nil : self
    }
}
