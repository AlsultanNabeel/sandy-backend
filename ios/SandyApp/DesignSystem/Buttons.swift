import SwiftUI

/// The three weights of a button: `main` is her body's blue, two in view at most, `second`
/// stands quietly beside it, `link` is words alone (cancel, delete, a way out).
struct SandyButtonStyle: ButtonStyle {
    enum Weight { case main, second, link }

    var weight = Weight.main
    /// The whole width of what holds it, or as wide as its words.
    var wide = true
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(weight == .link ? Theme.Typography.label : Theme.Typography.strong)
            .foregroundColor(weight == .link ? Theme.Colors.ice : Theme.Colors.eye)
            .multilineTextAlignment(.center)
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(maxWidth: wide ? .infinity : nil, minHeight: weight == .link ? 44 : 52)
            .background { fill }
            .contentShape(Capsule())
            .opacity(isEnabled ? 1 : 0.4)
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .animation(Animation.spring(response: 0.2, dampingFraction: 0.7).reduced, value: configuration.isPressed)
    }

    @ViewBuilder private var fill: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Corner.round, style: .continuous)
        switch weight {
        case .main: shape.fill(Theme.Colors.bodyFill)
        case .second: shape.fill(Theme.Colors.surface2)
        case .link: Color.clear
        }
    }
}

extension ButtonStyle where Self == SandyButtonStyle {
    static var sandyMain: SandyButtonStyle { SandyButtonStyle() }
    static var sandySecond: SandyButtonStyle { SandyButtonStyle(weight: .second) }
    static var sandyLink: SandyButtonStyle { SandyButtonStyle(weight: .link) }
    static func sandy(_ weight: SandyButtonStyle.Weight, wide: Bool = true) -> SandyButtonStyle {
        SandyButtonStyle(weight: weight, wide: wide)
    }
}

/// A button with words, a symbol before them when it helps, and dots while it works.
struct SandyButton: View {
    let title: String
    var systemImage: String?
    var weight = SandyButtonStyle.Weight.main
    var isLoading = false
    var wide = true
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: Theme.Spacing.sm) {
                if isLoading {
                    LoadingDots(color: Theme.Colors.eye)
                } else if let systemImage {
                    Image(systemName: systemImage).symbol(Theme.Icon.sm, weight: .semibold)
                }
                Text(title)
            }
        }
        .buttonStyle(.sandy(weight, wide: wide))
        .disabled(isLoading)
    }
}

/// Something with its own drawing that can be tapped: it gives a little under the finger.
struct PressScale: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .animation(Animation.spring(response: 0.2, dampingFraction: 0.7).reduced, value: configuration.isPressed)
    }
}

extension View {
    /// The look of a choice among a few: her body's blue when it is the one, quiet when it is not.
    func chip(_ on: Bool = false) -> some View {
        font(on ? Theme.Typography.label : Theme.Typography.quiet)
            .foregroundColor(on ? Theme.Colors.eye : Theme.Colors.text)
            .padding(.horizontal, Theme.Spacing.md)
            .frame(minHeight: 44)
            .background(Capsule().fill(on ? Theme.Colors.body : Theme.Colors.surface2))
            .contentShape(Capsule())
    }

    /// A symbol alone in a round button, 44 points to the finger.
    func roundButton(_ on: Bool = false) -> some View {
        symbol(Theme.Icon.md)
            .foregroundColor(on ? Theme.Colors.eye : Theme.Colors.ice)
            .frame(width: 44, height: 44)
            .background(Circle().fill(on ? Theme.Colors.body : Theme.Colors.surface2))
            .contentShape(Circle())
    }

    /// The button in a corner of a screen: a symbol in a quiet round.
    func cornerButton(_ ground: Color = Theme.Colors.surface1) -> some View {
        symbol(18)
            .foregroundColor(Theme.Colors.ice)
            .frame(width: 40, height: 40)
            .background(Circle().fill(ground))
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
    }

    /// A symbol alone at the end of a row or a field.
    func bareButton() -> some View {
        symbol(Theme.Icon.md)
            .foregroundColor(Theme.Colors.ice)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
    }
}

/// A few choices side by side in one track, the picked one in her body's blue.
struct SandySegments<Value: Hashable>: View {
    let options: [(value: Value, title: String)]
    @Binding var picked: Value

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.value) { option in
                let on = option.value == picked
                Button {
                    Haptics.play(.selection)
                    withAnimation(Animation.sandy.reduced) { picked = option.value }
                } label: {
                    Text(option.title)
                        .font(on ? Theme.Typography.label : Theme.Typography.quiet)
                        .foregroundColor(on ? Theme.Colors.eye : Theme.Colors.quiet)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                        .padding(.horizontal, Theme.Spacing.xs)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(Capsule().fill(on ? Theme.Colors.body : .clear))
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(4)
        .cardSurface(corner: Theme.Corner.round)
    }
}
