import Foundation

/// One frame as the shader takes it: the rows of `SandyUniforms` (SandyShapes.h), in its order.
struct SandyPicture {
    /// The part of the room's picture to draw: its middle (0, 0 is the picture's, up is up) and its
    /// height (1 is all of it).
    struct Part: Equatable {
        var x = 0.0, y = 0.0, height = 1.0
        static let all = Part()
    }

    /// What is behind her: the picture of her home, or the app's own screen.
    enum Ground: Double { case home = 1, dark = 0, light = -1 }

    static let rowCount = 28
    /// The most points a drawing can have.
    static let lineCount = 31

    let rows: [SIMD4<Float>]
    let said: [Float]
    let line: [SIMD4<Float>]

    /// One of her units in the room, how far the camera is from it, and how it sees the picture:
    /// the same numbers as in the shader and in the picture of her home.
    private static let size = 0.90, camera = 2.1, high = 0.13, eye = 0.10, down = 0.075, wide = 1.06 / 1.20

    init(_ f: SandyFrame, part: Part, pixels: Int, ground: Ground, poses: SandyPoses) {
        let points = (poses.drawings[f.drawing]?.points ?? []).prefix(Self.lineCount)
        rows = [
            Self.row(SIMD3(part.x, part.y, part.height), Double(pixels)),
            Self.row(f.stand, f.time),
            Self.row(f.base, f.width),
            Self.row(f.neck, f.face),
            Self.row(f.head, f.roll),
            Self.row(f.headSize, f.light),
            Self.row(f.look, f.warm),
            Self.row(f.left.shoulder, f.left.folded),
            Self.row(f.left.elbow, f.left.tucked),
            Self.row(f.left.hand, 0),
            Self.row(f.right.shoulder, f.right.folded),
            Self.row(f.right.elbow, f.right.tucked),
            Self.row(f.right.hand, 0),
            SIMD4<Float>(f.leftEye),
            SIMD4<Float>(f.rightEye),
            Self.row(f.eyeShape, f.mouth),
            Self.row(SIMD3(f.lid.x, f.lid.y, f.gaze.x), f.gaze.y),
            Self.row(SIMD3(f.blush, f.glasses, f.tear), ground.rawValue),
            Self.row(f.prop, 0),
            SIMD4<Float>(f.propAt),
            Self.row(f.sign, 0),
            Self.row(f.signAt, 0),
            Self.row(SIMD3(f.hat.x, f.hat.y, f.door), f.disco),
            Self.row(f.shelf, 0),
            Self.row(Self.headInPicture(f), 0),
            Self.row(Self.wall(poses.drawing), 0),
            Self.row(SIMD3(f.ink, f.inkLight, Double(points.count)), 0),
            Self.row(SIMD3(f.voice, f.talk, 0), 0)
        ]
        said = f.said.map { Float($0) }
        // Never empty: the shader is always given a line.
        line = points.isEmpty ? [.zero] : points.map { SIMD4(Float($0.x), Float($0.y), Float($0.pen), 0) }
    }

    private static func row(_ v: SIMD3<Double>, _ w: Double) -> SIMD4<Float> { SIMD4<Float>(SIMD4(v, w)) }

    /// A point of the room in the picture, and how big one of her units is there.
    private static func inPicture(_ p: SIMD3<Double>) -> SIMD3<Double> {
        let near = camera / (camera - p.z)
        return [p.x * near / wide, (eye + (p.y - high) * near + down) / wide, size * near / wide]
    }

    private static func headInPicture(_ f: SandyFrame) -> SIMD3<Double> {
        let c = cos(f.roll), s = sin(f.roll), up = f.head.y - 0.38
        let x = c * f.head.x + s * up, y = c * up - s * f.head.x + 0.38
        let turn = cos(f.face), side = sin(f.face)
        return inPicture(f.stand + size * SIMD3(turn * x + side * f.head.z, y, turn * f.head.z - side * x))
    }

    /// The origin of what she draws: a hand's length in front of the place she draws from.
    private static func wall(_ place: SandyPlace) -> SIMD3<Double> {
        inPicture([place.x, -0.55, place.z + size * 0.15])
    }
}
