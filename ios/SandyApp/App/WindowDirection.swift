import SwiftUI

/// The app's language decides its direction, whatever the phone's own is. A sheet, a pushed
/// screen's bar and a menu take theirs from the window, not from the environment of the screen that
/// opened them: with the phone in English every sheet came out left to right in Arabic, and its rows
/// of choices opened scrolled past them.
struct WindowDirection: UIViewRepresentable {
    let direction: LayoutDirection

    func makeUIView(context: Context) -> Setter { Setter() }

    func updateUIView(_ view: Setter, context: Context) {
        view.direction = direction == .rightToLeft ? .rightToLeft : .leftToRight
    }

    final class Setter: UIView {
        var direction: UITraitEnvironmentLayoutDirection = .unspecified {
            didSet { if direction != oldValue { set() } }
        }

        override func didMoveToWindow() {
            super.didMoveToWindow()
            set()
        }

        private func set() {
            // Never read first: an override that was not set yet throws.
            guard let window, direction != .unspecified else { return }
            window.traitOverrides.layoutDirection = direction
            // The back button lays its arrow and title out by this one, not by the trait.
            let side: UISemanticContentAttribute = direction == .rightToLeft ? .forceRightToLeft : .forceLeftToRight
            UINavigationBar.appearance().semanticContentAttribute = side
            UIView.appearance(whenContainedInInstancesOf: [UINavigationBar.self]).semanticContentAttribute = side
        }
    }
}
