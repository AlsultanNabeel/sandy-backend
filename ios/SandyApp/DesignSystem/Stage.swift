import SwiftUI

/// Sandy at the top of a screen that is about one thing: she stands in her own light, which is the
/// ground there and ends in the dark of her home, up under the clock.
struct SandyScene: View {
    var mood = "idle"
    var play: SandyPlay?
    var height: CGFloat = 340
    /// How loud her voice is right now, 0...1.
    var loudness: () -> Double = { 0 }

    var body: some View {
        SandyFigure(size: height * 0.86, mood: mood, play: play, loudness: loudness)
            .frame(maxWidth: .infinity)
            .frame(height: height, alignment: .bottom)
            .background(alignment: .bottom) {
                // Past the margins of a page that has them.
                SceneLight().frame(height: height * 1.4).padding(.horizontal, -Theme.Spacing.lg)
            }
    }
}

/// The light behind her, without her.
private struct SceneLight: View {
    var body: some View {
        ZStack {
            LinearGradient(stops: [.init(color: Theme.Colors.surface1, location: 0),
                                   .init(color: Theme.Colors.surface2, location: 0.5),
                                   .init(color: Theme.Colors.home, location: 1)],
                           startPoint: .top, endPoint: .bottom)
            RadialGradient(colors: [Theme.Colors.deep.opacity(0.7), Theme.Colors.deep.opacity(0)],
                           center: UnitPoint(x: 0.5, y: 0.6), startRadius: 0, endRadius: 240)
        }
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.35),
                                     .init(color: .black, location: 0.72), .init(color: .clear, location: 1)],
                             startPoint: .top, endPoint: .bottom))
        .accessibilityHidden(true)
    }
}

/// A screen about one thing: her, a quiet word over it, the thing itself, a line under it, and what
/// can be done. It scrolls only when the text is large.
struct StagePage<Content: View>: View {
    var mood = "idle"
    var caption: String?
    /// The word over it needs care.
    var warns = false
    let title: String
    var line: String?
    @ViewBuilder var content: () -> Content

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.lg) {
                SandyScene(mood: mood)
                StageWords(caption: caption, warns: warns, title: title, line: line)
                    .padding(.horizontal, Theme.Spacing.lg)
                content()
                    .padding(.horizontal, Theme.Spacing.lg)
            }
            .padding(.bottom, Theme.Spacing.lg)
        }
        .scrollBounceBehavior(.basedOnSize)
        .background(SandyBackground())
    }
}

/// The words of such a screen, in its middle.
struct StageWords: View {
    var caption: String?
    var warns = false
    let title: String
    /// The number of the screen, larger than a title.
    var isNumber = false
    var line: String?

    var body: some View {
        VStack(spacing: Theme.Spacing.xs) {
            if let caption {
                Text(verbatim: caption)
                    .font(Theme.Typography.quiet)
                    .foregroundColor(warns ? Theme.Colors.warning : Theme.Colors.quiet)
                    .contentTransition(.numericText())
            }
            Text(verbatim: title)
                .font(isNumber ? Theme.Typography.number : Theme.Typography.title)
                .foregroundColor(Theme.Colors.eye)
                .lineLimit(isNumber ? 1 : 4)
                .minimumScaleFactor(0.6)
                .fixedSize(horizontal: false, vertical: true)
                .contentTransition(isNumber ? .numericText() : .opacity)
                .accessibilityAddTraits(.isHeader)
            if let line {
                Text(verbatim: line)
                    .foregroundColor(Theme.Colors.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }
}

/// A list with nothing in it yet: her, and one line of what would be there.
struct EmptyStage: View {
    let line: String
    var mood = "idle"

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            SandyFigure(size: 180, mood: mood).accessibilityHidden(true)
            Text(verbatim: line)
                .foregroundColor(Theme.Colors.quiet)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(Theme.Spacing.lg)
        .accessibilityElement(children: .combine)
    }
}
