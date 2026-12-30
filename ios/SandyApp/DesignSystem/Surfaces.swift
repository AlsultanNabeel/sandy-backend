import SwiftUI

/// Her dark home behind every screen.
struct SandyBackground: View {
    var body: some View {
        Theme.Colors.home.ignoresSafeArea()
    }
}

extension View {
    /// The one card level: a flat fill and a hairline, no shine and no shadow. Rows stand on the
    /// screen itself; a card is for something that stands apart (a question, a device).
    func cardSurface(corner: CGFloat = Theme.Corner.card, fill: Color = Theme.Colors.surface1) -> some View {
        let shape = RoundedRectangle(cornerRadius: corner, style: .continuous)
        return background(shape.fill(fill))
            .clipShape(shape)
            .overlay(shape.strokeBorder(Theme.Colors.line, lineWidth: 1))
    }

    /// A field: round ends, at least as tall as the main button.
    func sandyField() -> some View {
        font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.text)
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(maxWidth: .infinity, minHeight: 52, alignment: .leading)
            .cardSurface(corner: Theme.Corner.round)
    }

    /// The field he writes to her in, its round button inside its end (and one at its start with a smaller `leading`); it grows with the words.
    func writingField(_ focused: Bool, leading: CGFloat = Theme.Spacing.lg) -> some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Corner.round, style: .continuous)
        return multilineTextAlignment(.leading)
            .padding(.leading, leading)
            .padding([.trailing, .vertical], Theme.Spacing.xs)
            .frame(minHeight: 52)
            .background(shape.fill(Theme.Colors.surface1))
            .overlay(shape.strokeBorder(focused ? Theme.Colors.rim.opacity(0.6) : Theme.Colors.line, lineWidth: 1))
    }
}

/// A line that fills: a budget, a session, an allowance. `share` is 0...1; amber when it warns.
struct FillLine: View {
    let share: Double
    var warns = false

    var body: some View {
        Capsule()
            .fill(Theme.Colors.surface2)
            .frame(height: 8)
            .overlay(alignment: .leading) {
                FractionWidth(share: min(max(share, 0), 1)) {
                    Capsule().fill(warns ? AnyShapeStyle(Theme.Colors.warning) : AnyShapeStyle(Theme.Colors.lineFill))
                }
            }
            .clipShape(Capsule())
            .animation(Animation.sandy.reduced, value: share)
            .accessibilityHidden(true)
    }
}

/// Its one child at a share of the width offered, without a `GeometryReader`.
private struct FractionWidth: Layout {
    let share: Double

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let size = proposal.replacingUnspecifiedDimensions()
        return CGSize(width: size.width * share, height: size.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
    }
}
