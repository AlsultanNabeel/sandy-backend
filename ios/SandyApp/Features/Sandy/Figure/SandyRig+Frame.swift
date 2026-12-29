import Foundation

/// What to draw of her now: a handful of numbers in her own space, but for `stand` (where she stands
/// in the room). `SandyPainter` hands them to the shader.
struct SandyFrame {
    /// One arm: shoulder, the point that bends it, the hand, and how far it is folded in front of her.
    struct Arm {
        var shoulder = SIMD3<Double>(), elbow = SIMD3<Double>(), hand = SIMD3<Double>()
        var folded = 0.0, tucked = 0.0
    }
    /// One eye: how open, how much a line, how much squeezed from the side, its size.
    typealias Eye = SIMD4<Double>

    var time = 0.0
    var stand = SIMD3<Double>(), face = 0.0, roll = 0.0
    var base = SIMD3<Double>(), neck = SIMD3<Double>(), head = SIMD3<Double>()
    var headSize = SIMD3<Double>(), width = 1.0
    /// Her head turned right, down, and on its side.
    var look = SIMD3<Double>()
    var left = Arm(), right = Arm()
    var leftEye = Eye(), rightEye = Eye()
    /// The eye's line: bend, a pointed roof, round. The lid: how far down, how slanted. The pupils: gaze, cross.
    var eyeShape = SIMD3<Double>(), lid = SIMD2<Double>(), gaze = SIMD2<Double>()
    var mouth = 0.0, blush = 0.0, glasses = 0.0, tear = 0.0
    var light = 1.0, warm = 0.0
    /// Held: which one, how much of it there is, its size; and where it is and how it turns.
    var prop = SIMD3<Double>(), propAt = SIMD4<Double>()
    /// The sign beside her head: which, how much, how far it has fallen; one that moves, where and how far along.
    var sign = SIMD3<Double>(), signAt = SIMD3<Double>()
    var hat = SIMD2<Double>()
    /// The door's light, the rings in colours; the light on the shelf (where, how much).
    var door = 0.0, disco = 0.0, shelf = SIMD3<Double>()
    /// The line on the wall, how much of its length there is, and how bright it is.
    var drawing = "", ink = 0.0, inkLight = 0.0
    /// Her voice: how loud, whether she is at a word, and the last second of it.
    var voice = 0.0, talk = 0.0, said: [Double] = []
}

private func mix(_ a: Double, _ b: Double, _ k: Double) -> Double { a + (b - a) * k }

private func smooth(_ a: Double, _ b: Double, _ x: Double) -> Double {
    let k = min(max((x - a) / (b - a), 0), 1)
    return k * k * (3 - 2 * k)
}

extension SandyRig {
    /// Her springs with the quick movements laid on top, and what follows from them for every part.
    private struct Now {
        var at: [Double]
        var shake = 0.0, bounce = 0.0, stretch = 1.0

        subscript(_ c: SandyControl) -> Double { at[c.rawValue] }

        /// A point of her body, swayed, stretched and leaning.
        func bend(_ x: Double, _ y: Double, _ z: Double) -> SIMD3<Double> {
            [x + shake + self[.sway] * y * 1.7, y * stretch, z + self[.lean] * y * y * 2]
        }
    }

    /// How many of the last second's voice levels a frame carries, four steps apart.
    static let saidCount = 32

    func frame() -> SandyFrame {
        let now = laidOver()
        let rise = now[.rise], fat = 1 / now.stretch.squareRoot()
        var f = SandyFrame()
        f.time = time
        f.stand = [x.at, -0.55 + y.at + max(now[.hover], 0) + abs(now.bounce), z.at]
        f.face = now[.face]
        f.roll = now[.roll]
        f.base = now.bend(0, 0.150, 0)
        f.base.y = max(f.base.y, 0.142)
        f.neck = now.bend(0, 0.345 + rise, 0)
        f.head = now.bend(0, 0.520 + rise * 1.15, 0)
        f.head.y += 0.004 * sin(time * 1.9)
        f.width = fat
        f.headSize = [0.300 * fat, 0.192 * now.stretch, 0.245 * fat]
        f.look = [now[.lookX], now[.lookY], now[.tilt] + now[.sway] * 0.8 + lag.at]
        f.left = arm(now, side: -1)
        f.right = arm(now, side: 1)
        face(now, &f)
        around(now, &f)
        f.voice = level
        f.talk = talk
        f.said = (0..<Self.saidCount).map { said[(saidAt + $0 * 4) % Self.voiceSteps] }
        return f
    }

    private func laidOver() -> Now {
        var now = Now(at: springs.map(\.at))
        for wave in buzz {
            let v = buzzShown * wave.value(at: time)
            switch wave.part {
            case .control(let c): now.at[c.rawValue] += v
            case .bounce: now.bounce += v
            case .shake: now.shake += v
            }
        }
        for c in poses.unit { now.at[c.rawValue] = min(max(now[c], 0), 1) }
        now.stretch = 1 + squash.at + abs(now.bounce) * 0.5
        return now
    }

    private func arm(_ now: Now, side: Double) -> SandyFrame.Arm {
        let isLeft = side < 0
        let hand = isLeft ? SIMD3(now[.leftX], now[.leftY], now[.leftZ])
                          : SIMD3(now[.rightX], now[.rightY], now[.rightZ])
        let out = now[isLeft ? .bL : .bR], hang = now[isLeft ? .dL : .dR], tuck = now[isLeft ? .tuckL : .tuckR]
        let rise = now[.rise], folded = smooth(0.10, 0.22, hand.z)
        var a = SandyFrame.Arm(folded: folded, tucked: tuck)
        a.shoulder = now.bend(side * mix(0.070, 0.094, folded), mix(0.292, 0.312, folded) + rise * 0.9,
                              mix(0.012, 0.052, folded))
        a.hand = [hand.x + now.shake + now[.sway] * hand.y * 1.7,
                  max(hand.y * mix(1, now.stretch, 0.7) + rise * 0.55 - y.speed * 0.030, 0.050),
                  hand.z + now[.lean] * hand.y * hand.y * 2]
        // The elbow stands out of the middle; the point that bends the arm through it is twice as far.
        let middle = (a.shoulder + a.hand) / 2
        let elbow = middle + SIMD3(side * 0.80, -hang, mix(mix(0.05, 0.30, folded), -0.55, min(1, tuck))) * out
        a.elbow = 2 * elbow - middle + 1e-4
        return a
    }

    private func face(_ now: Now, _ f: inout SandyFrame) {
        let open = min(max(now[.eyes], 0), 1.3) * blink(now)
        func eye(_ side: Double, _ size: Double) -> SandyFrame.Eye {
            [open, now[.curve] * (1 - side), side, max(size, 0.3)]
        }
        f.leftEye = eye(now[.sideL], now[.sizeL])
        f.rightEye = eye(now[.sideR], now[.sizeR])
        f.eyeShape = [now[.bend], now[.sharp], now[.round]]
        f.lid = [now[.lid], now[.slant]]
        f.gaze = [now[.gaze], now[.cross]]
        f.mouth = now[.mouth]
        f.blush = now[.blush]
        f.glasses = now[.glasses]
        f.tear = now[.tear]
        f.light = now[.light]
        f.warm = now[.warm]
    }

    /// Now and then, sometimes twice; never while her eyes are a line or she stares.
    private func blink(_ now: Now) -> Double {
        func chance(_ n: Double) -> Double {
            let s = sin(n * 91.7) * 4373.5
            return s - s.rounded(.down)
        }
        func lid(_ s: Double) -> Double { 1 - smooth(0, 0.06, s) * (1 - smooth(0.09, 0.17, s)) }
        let n = (time / 3.3).rounded(.down), s = time - n * 3.3 - 0.6 - 1.8 * chance(n)
        let twice = chance(n + 7) > 0.7
        return mix(min(lid(s), twice ? lid(s - 0.24) : 1), 1, max(now[.curve], now[.open]))
    }

    private func around(_ now: Now, _ f: inout SandyFrame) {
        let py = now[.propY]
        f.prop = [Double(prop.id), prop.shown, now[.propS]]
        f.propAt = [now[.propX] + now[.sway] * py * 1.7, py * mix(1, now.stretch, 0.7) + now[.rise] * 0.55,
                    now[.propZ] + now[.lean] * py * py * 2, now[.propTurn] + now[.sway]]
        f.sign = [Double(sign.id), smooth(0, 1, sign.shown), now[.fall]]
        f.signAt = [now[.actX], now[.actY], now[.actS]]
        f.hat = [Double(hat.id), smooth(0, 1, hat.shown)]
        f.door = now[.door]
        f.disco = now[.disco]
        f.shelf = [now[.shelfX], now[.shelfY], now[.shelf]]
        f.drawing = drawing.id
        f.ink = (poses.drawings[drawing.id]?.length ?? 0) * ink
        f.inkLight = smooth(0, 1, drawing.shown)
    }
}
