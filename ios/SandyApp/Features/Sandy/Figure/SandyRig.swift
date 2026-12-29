import Foundation

/// How she moves. Every control is a spring towards its target, so she blends from wherever she is
/// and no way from one pose to another is written by hand. `play` changes her mood, `move` plays a
/// small move or a scene over it, `step` runs the springs and `frame()` (SandyRig+Frame.swift) gives
/// the numbers to draw. No drawing here.
struct SandyRig {
    /// A spring: where it is and how fast it goes.
    struct Spring {
        var at = 0.0, speed = 0.0

        mutating func pull(to target: Double, hz: Double, damp: Double, _ dt: Double) {
            let w = 2 * .pi * hz
            speed += (w * w * (target - at) - 2 * damp * w * speed) * dt
            at += speed * dt
        }
    }

    /// A prop, a sign, a hat, a drawing: one at a time. What is there goes first, then the new one
    /// comes. `shown` is how much of it there is.
    struct Shown<ID: Equatable> {
        let none: ID
        var id: ID
        var shown = 0.0

        init(none: ID) {
            self.none = none
            id = none
        }

        /// True as the old one is gone and the new one takes its place.
        mutating func turn(to new: ID, _ dt: Double, out: Double, come: Double) -> Bool {
            if id == new {
                shown = id == none ? 0 : min(shown + dt / come, 1)
                return false
            }
            shown -= dt / out
            guard shown <= 0 else { return false }
            shown = 0
            id = new
            return true
        }
    }

    /// Her voice's last second, a level for each step; it runs from her mouth over her.
    static let voiceSteps = 130
    static let tick = 1.0 / 120
    private static let pen = 0.50, gravity = 3.8
    /// The head follows a little later than the body.
    private static let head = SandyControl.tilt.rawValue...SandyControl.lookY.rawValue
    /// What a prop she holds keeps in place until it has gone.
    private static let inHand: [SandyControl] = [.propX, .propY, .propZ, .propTurn, .propS]
    private static let holding: [SandyControl] = [.leftX, .leftY, .leftZ, .rightX, .rightY, .rightZ,
                                                  .bL, .bR, .dL, .dR] + inHand

    let poses: SandyPoses
    /// How loud she is now, 0...1: the level of her real voice. Heard only while she speaks.
    var loudness = 0.0

    private(set) var time = 0.0
    private(set) var springs: [Spring]
    private(set) var x = Spring(), z = Spring(), y = Spring()
    /// Squash and stretch, and her head following a sway a little late.
    private(set) var squash = Spring(), lag = Spring()
    private(set) var prop = Shown(none: 0), sign = Shown(none: 0), hat = Shown(none: 0)
    private(set) var drawing = Shown(none: "")
    private(set) var ink = 0.0
    /// The quick movements: whose they are, and how much of them there is.
    private(set) var buzz: [SandyWave] = [], buzzShown = 0.0
    private(set) var level = 0.0, talk = 0.0
    private(set) var said = [Double](repeating: 0, count: voiceSteps), saidAt = 0

    private(set) var mood: SandyAct
    /// The mood, or the move over it.
    private(set) var act: SandyAct
    private var clock = 0.0, last = -1, back = 0.0, again = 0
    private var target: SandyPose
    private var kept: [Double]?
    private var waited = 0.0, slow = 0.0, over = 0.0
    private var buzzOwner = ""

    init(mood name: String = "idle", poses: SandyPoses = .shared) {
        self.poses = poses
        springs = poses.rest.numbers.map { Spring(at: $0) }
        mood = poses.mood(name)
        act = mood
        target = poses.rest
        x.at = poses.rest.place.x
        z.at = poses.rest.place.z
        play(name)
        for _ in 0..<240 { tick(Self.tick) }   // into the pose, before anybody looks
        time = 0
        play(name)
    }

    // MARK: What she does

    /// Her mood; a move or a scene under way ends at once.
    mutating func play(_ name: String) {
        mood = poses.mood(name)
        begin(mood)
    }

    /// A small move or a scene, then back to her mood. `seconds` longer than its own length repeats
    /// the part of it that can.
    mutating func move(_ name: String, seconds: Double = 0) {
        guard let play = poses.play(name) else { return }
        if act.length == nil { back = mood.back ?? clock }
        begin(play)
        if let hold = play.hold, let length = play.length {
            again = Int((max(0, seconds - length) / (hold.upperBound - hold.lowerBound)).rounded())
        }
    }

    mutating func step(_ dt: Double) {
        over += min(dt, 0.1)
        while over >= Self.tick {
            tick(Self.tick)
            over -= Self.tick
        }
    }

    private mutating func begin(_ new: SandyAct) {
        act = new
        clock = 0
        last = -1
        again = 0
        aim()
    }

    /// To a second of the act, its beats up to there taken as played.
    private mutating func jump(to second: Double) {
        clock = second
        last = act.beats.lastIndex { $0.at <= second } ?? -1
        aim()
    }

    /// The target: rest, then the act's pose, then every beat so far.
    private mutating func aim() {
        target = poses.rest
        act.pose.apply(to: &target)
        for beat in act.beats where beat.at <= clock { beat.set.apply(to: &target) }
    }

    // MARK: One step

    private mutating func tick(_ dt: Double) {
        time += dt
        clock += dt
        goRound(dt)
        var once = SandyChange()
        if let now = act.beats.lastIndex(where: { $0.at <= clock }), now > last {
            last = now
            once = act.beats[now].set
            aim()
        }
        var to = target
        for wave in act.waves {
            if case .control(let c) = wave.part { to[c] += wave.value(at: time) }
        }
        carry(&to, dt)
        draw(&to, dt)
        jumpAndLand(once, dt)
        if act.talks { speak(&to, dt) } else { hear(0, dt) }
        follow(to, dt)
        shiver(dt)
    }

    /// A mood goes round; a move repeats what it can, then gives way to the mood.
    private mutating func goRound(_ dt: Double) {
        if let length = act.length {
            if again > 0, let hold = act.hold, clock >= hold.upperBound {
                again -= 1
                jump(to: hold.lowerBound)
            } else if clock >= length {
                act = mood
                jump(to: back)
            }
        }
        if act.length == nil, let loop = act.loop, clock >= loop.upperBound {
            clock = loop.lowerBound + (clock - loop.upperBound)
            last = act.beats.lastIndex { $0.at < clock - dt } ?? -1
            aim()
        }
    }

    /// What she holds fades out where it is, still in her hands, and only then do the hands move on.
    /// A new one lights up at full size once they are in place.
    private mutating func carry(_ to: inout SandyPose, _ dt: Double) {
        if prop.id != to.prop, prop.shown > 0.25, let kept {
            for (c, v) in zip(Self.holding, kept) { to[c] = v }
        } else if prop.id == to.prop, to.prop != 0 {
            kept = Self.holding.map { to[$0] }
        }
        waited = prop.id == to.prop && to.prop != 0 && prop.shown == 0 ? waited + dt : 0
        if prop.id != to.prop || to.prop == 0 || prop.shown > 0 || waited > 0.30,
           prop.turn(to: to.prop, dt, out: 0.28, come: 0.42) {
            place(Self.inHand, as: to)
        }
        if sign.turn(to: to.sign, dt, out: 0.22, come: 0.35) { place([.actX, .actY, .actS], as: to) }
        _ = hat.turn(to: to.hat, dt, out: 0.25, come: 0.30)
    }

    private mutating func place(_ controls: [SandyControl], as pose: SandyPose) {
        for c in controls { springs[c.rawValue] = Spring(at: pose[c]) }
    }

    /// On the wall the line grows at an even speed, and her hand and eyes are where it is.
    private mutating func draw(_ to: inout SandyPose, _ dt: Double) {
        if drawing.turn(to: to.drawing, dt, out: 0.6, come: 0.35) { ink = to[.inkStart] }
        guard drawing.id == to.drawing, to[.ink] > ink, let line = poses.drawings[drawing.id] else { return }
        ink = min(to[.ink], ink + Self.pen * dt / line.length)
        let pen = line.pen(at: ink)
        to[.rightX] = pen.x - 0.050
        to[.rightY] = pen.y - 0.020
        to[.rightZ] = 0.150
        to[.bR] = 0.035
        to[.lookX] = 0.10 + 0.34 * (pen.x - 0.30)
        to[.lookY] = 0.45 * (0.45 - pen.y)
        to[.sway] = 0.30 * (pen.x - 0.42)
    }

    /// She is thrown up, falls, and the landing squashes her.
    private mutating func jumpAndLand(_ once: SandyChange, _ dt: Double) {
        if once.hop > 0, y.at <= 0 { y = Spring(at: 1e-4, speed: once.hop) }
        squash.speed -= once.thump
        springs[SandyControl.face.rawValue].at -= 2 * .pi * once.spin
        if y.at > 0 {
            y.speed -= Self.gravity * dt
            y.at += y.speed * dt
            if y.at <= 0 {
                squash.speed += y.speed * 2.6
                y = Spring()
            }
        }
        squash.pull(to: y.at > 0 ? min(max(y.speed * 0.13, -0.05), 0.14) : 0, hz: 2.7, damp: 0.34, dt)
        squash.at = min(max(squash.at, -0.24), 0.22)
    }

    /// One voice level drives the light, the head and the hands. In a pause they all settle.
    private mutating func speak(_ to: inout SandyPose, _ dt: Double) {
        hear(min(max(loudness, 0), 1), dt)
        for (hand, side) in [([SandyControl.leftX, .leftY, .leftZ], -1.0), ([.rightX, .rightY, .rightZ], 1.0)] {
            for (c, quiet) in zip(hand, [side * 0.200, 0.150, 0.120]) { to[c] = quiet + (to[c] - quiet) * talk }
            to[hand[0]] += side * 0.030 * level
            to[hand[1]] += 0.050 * level
        }
        to[.tilt] *= talk
        to[.lean] *= talk
        to[.lookY] -= 0.09 * level * talk
        to[.rise] += 0.014 * level
    }

    private mutating func hear(_ loud: Double, _ dt: Double) {
        level += (loud - level) * min(1, dt * (loud > level ? 26 : 15))
        talk += ((loud > 0.05 ? 1 : 0) - talk) * min(1, dt * (loud > 0.05 ? 7 : 2.2))
        slow += (level - slow) * min(1, dt * 9)
        saidAt = (saidAt + Self.voiceSteps - 1) % Self.voiceSteps
        said[saidAt] = min(max((level - 0.62 * slow) * 1.75, 0), 1)
    }

    private mutating func follow(_ to: SandyPose, _ dt: Double) {
        let hz = to.speed ?? act.speed
        x.pull(to: to.place.x, hz: 0.8, damp: 1, dt)
        z.pull(to: to.place.z, hz: 0.8, damp: 1, dt)
        let handsFrom = SandyControl.leftX.rawValue
        for i in 0..<handsFrom {
            if let own = poses.speeds[i] {
                springs[i].pull(to: to.numbers[i], hz: own, damp: 0.92, dt)
            } else {
                springs[i].pull(to: to.numbers[i], hz: Self.head.contains(i) ? hz * 0.92 : hz, damp: 0.72, dt)
            }
        }
        for i in handsFrom..<SandyControl.count { springs[i].pull(to: to.numbers[i], hz: hz * 1.15, damp: 0.62, dt) }
        lag.pull(to: min(max(-springs[SandyControl.sway.rawValue].speed * 0.35, -0.2), 0.2), hz: 1.6, damp: 0.4, dt)
    }

    /// The quick movements of one act fade out before those of the next fade in.
    private mutating func shiver(_ dt: Double) {
        let runs = !act.buzz.isEmpty && (act.quick.map { clock > $0.lowerBound && clock < $0.upperBound } ?? true)
        let owner = runs ? act.name : ""
        if buzzOwner == owner {
            buzzShown += (1 - buzzShown) * min(1, dt * 5)
        } else {
            buzzShown -= dt * 6
            if buzzShown <= 0 {
                buzzShown = 0
                buzzOwner = owner
                buzz = runs ? act.buzz : []
            }
        }
    }
}
