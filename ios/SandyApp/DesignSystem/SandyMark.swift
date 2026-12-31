import SwiftUI

/// Her mark: her head with the light as a crescent on top, and her two leaning eyes. Drawn, so it
/// is sharp at any size; also in the widgets, so it leans on nothing but `Theme`.
struct SandyMark: View {
    var width: CGFloat = 98

    /// The drawing is 224 wide and 160 high.
    private static let drawing = CGSize(width: 224, height: 160)

    var body: some View {
        Canvas { context, size in
            context.scaleBy(x: size.width / Self.drawing.width, y: size.height / Self.drawing.height)
            let rim = Gradient(stops: [.init(color: Theme.Colors.ice, location: 0),
                                       .init(color: Theme.Colors.rim, location: 0.16),
                                       .init(color: Theme.Colors.light, location: 0.55),
                                       .init(color: Theme.Colors.body, location: 1)])
            context.fill(Self.rimPath, with: .linearGradient(rim, startPoint: CGPoint(x: 112, y: 10),
                                                             endPoint: CGPoint(x: 112, y: 150)))
            let face = Gradient(colors: [Theme.Colors.deep, Color(hex: 0x0C56C2)])
            context.fill(Self.facePath, with: .radialGradient(face, center: CGPoint(x: 112, y: 95),
                                                              startRadius: 0, endRadius: 100))
            for eye in Self.eyes { context.fill(eye, with: .color(Theme.Colors.eye)) }
        }
        .frame(width: width, height: width * Self.drawing.height / Self.drawing.width)
        // Never turned round in Arabic: she leans one way.
        .environment(\.layoutDirection, .leftToRight)
        .accessibilityHidden(true)
    }

    private static let rimPath = oval(CGRect(x: 8, y: 10, width: 208, height: 140), mid: 80,
                                      reach: CGSize(width: 60, height: 40))
    private static let facePath = oval(CGRect(x: 23, y: 31, width: 178, height: 106), mid: 84,
                                       reach: CGSize(width: 51, height: 30))
    private static let eyes = [CGPoint(x: 84, y: 83), CGPoint(x: 146, y: 86)].map { middle in
        Path(roundedRect: CGRect(x: -9, y: -21, width: 18, height: 42), cornerRadius: 9)
            .applying(CGAffineTransform(rotationAngle: 5 * .pi / 180))
            .applying(CGAffineTransform(translationX: middle.x, y: middle.y))
    }

    /// Her head's outline in `box`: four curves between its top, sides and bottom.
    private static func oval(_ box: CGRect, mid: CGFloat, reach: CGSize) -> Path {
        let centre: CGFloat = 112
        let (left, right, top, bottom) = (box.minX, box.maxX, box.minY, box.maxY)
        return Path { path in
            path.move(to: CGPoint(x: centre, y: top))
            path.addCurve(to: CGPoint(x: right, y: mid), control1: CGPoint(x: centre + reach.width, y: top),
                          control2: CGPoint(x: right, y: mid - reach.height))
            path.addCurve(to: CGPoint(x: centre, y: bottom), control1: CGPoint(x: right, y: mid + reach.height),
                          control2: CGPoint(x: centre + reach.width, y: bottom))
            path.addCurve(to: CGPoint(x: left, y: mid), control1: CGPoint(x: centre - reach.width, y: bottom),
                          control2: CGPoint(x: left, y: mid + reach.height))
            path.addCurve(to: CGPoint(x: centre, y: top), control1: CGPoint(x: left, y: mid - reach.height),
                          control2: CGPoint(x: centre - reach.width, y: top))
            path.closeSubpath()
        }
    }
}
