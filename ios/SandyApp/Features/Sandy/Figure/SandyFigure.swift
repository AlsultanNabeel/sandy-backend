import SwiftUI

/// Sandy: a being of light, drawn as she is in her approved design. The one view of her in the app;
/// `mood` is a name from the table (`sandy_poses.json`), the same names the server and the robot use.
struct SandyFigure: View {
    enum Look {
        /// Her head and shoulders in a round window into her home: small, beside words.
        case portrait
        /// All of her on the app's own screen, light or dark.
        case whole
        /// All of her in her home, a square picture.
        case home
    }

    var size: CGFloat
    var look = Look.whole
    var mood = "idle"
    var play: SandyPlay?
    /// Off, she is a picture: for lists, where only the newest one moves.
    var moves = true
    /// How loud her voice is right now, 0...1.
    var loudness: () -> Double = { 0 }

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.displayScale) private var displayScale
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        Group {
            if look == .portrait { framed.clipShape(Circle()) } else { framed }
        }
        .accessibilityElement()
        .accessibilityLabel(LanguageManager.shared.s("common.sandy"))
    }

    private var framed: some View {
        her
            .frame(width: drawn, height: drawn)
            .background { if look != .whole { home } }
            .offset(y: look == .whole ? -Self.wholeUp * drawn : 0)
            .frame(width: size, height: size)
    }

    @ViewBuilder private var her: some View {
        if let painter = SandyPainter.shared {
            let speaks = SandyPoses.shared.mood(mood).talks
            if moves && (!reduceMotion || speaks) {
                SandyStage(painter: painter, mood: mood, play: play, part: part, ground: ground,
                           loudness: loudness, onlyVoice: reduceMotion)
            } else if let still = painter.still(mood, part, ground: ground, pixels: pixels) {
                Image(uiImage: still).resizable()
            }
        }
    }

    /// The still picture of her home behind her, the same part of it.
    private var home: some View {
        let all = drawn / part.height
        return Image("SandyHome")
            .resizable()
            .frame(width: all, height: all)
            .offset(x: -part.x * all, y: part.y * all)
    }

    // MARK: How she is framed

    /// On the app's screen her light runs past her own square, so the drawing is larger than it: this
    /// part of the drawing is her, this far below its middle.
    private static let wholeSize = 0.64, wholeUp = 0.085

    private var drawn: CGFloat { look == .whole ? size / Self.wholeSize : size }

    private var part: SandyPicture.Part {
        switch look {
        case .portrait: return .init(y: 0.015, height: 0.60)
        case .whole: return .init(y: -0.05, height: 1.10)
        case .home: return .all
        }
    }

    private var ground: SandyPicture.Ground {
        look != .whole ? .home : colorScheme == .light ? .light : .dark
    }

    private var pixels: Int { Int((drawn * displayScale).rounded()) }
}

#Preview("Sandy") {
    VStack(spacing: 24) {
        SandyFigure(size: 28, look: .portrait, mood: "thinking")
        SandyFigure(size: 120, mood: "love")
        SandyFigure(size: 300, look: .home, mood: "speaking", loudness: { 0.6 })
    }
    .padding()
}
