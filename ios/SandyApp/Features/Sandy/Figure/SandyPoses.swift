import Foundation

/// Every number that moves her: the moods, the small moves, the scenes of real work and what she
/// draws on her wall, read from `sandy_poses.json`. That file is the one table: change a pose there.
///
/// The space is hers: the floor is y = 0, the top of her head is near 0.72, x is right on the screen
/// and z is towards you.

/// One thing about her that a pose can set. The names are the table's.
enum SandyControl: Int, CaseIterable {
    // The whole of her: turned, risen, swaying, leaning, floating, rolled over.
    case face, rise, sway, lean, hover, roll
    // Her head.
    case tilt, lookX, lookY
    // How far each elbow stands out and hangs, and whether it rests in her side.
    case bL, dL, bR, dR, tuckL, tuckR
    // Her eyes.
    case eyes, round, sizeL, sizeR, curve, bend, sharp, sideL, sideR, lid, slant, gaze, cross, open
    // The rest of her.
    case mouth, blush, glasses, warm, light, tear
    // What she holds, and a sign that moves by itself.
    case propX, propY, propZ, propTurn, propS, actX, actY, actS, fall
    // Her home: the door, the rings under her, the shelf, the wall.
    case door, disco, shelf, shelfX, shelfY, ink, inkStart
    // Where each hand is (the table's `L` and `R`).
    case leftX, leftY, leftZ, rightX, rightY, rightZ

    /// By its name in the table; a hand's three numbers are `L0`...`R2`.
    static let byName: [String: SandyControl] = {
        var names = Dictionary(uniqueKeysWithValues: allCases.map { (String(describing: $0), $0) })
        for (i, c) in [leftX, leftY, leftZ].enumerated() { names["L\(i)"] = c }
        for (i, c) in [rightX, rightY, rightZ].enumerated() { names["R\(i)"] = c }
        return names
    }()
    static let count = allCases.count
}

/// A row of numbers, one for each `SandyControl`.
struct SandyPose {
    var numbers = [Double](repeating: 0, count: SandyControl.count)
    var place = SandyPlace(x: 0, z: 0)
    /// Numbers the shader knows them by; 0 is none.
    var prop = 0, sign = 0, hat = 0
    var drawing = ""
    /// How fast she goes to it (a spring's speed).
    var speed: Double?

    subscript(_ c: SandyControl) -> Double {
        get { numbers[c.rawValue] }
        set { numbers[c.rawValue] = newValue }
    }
}

struct SandyPlace: Equatable {
    var x: Double, z: Double
}

/// What a pose or a beat changes; the rest stays.
struct SandyChange {
    var numbers: [(SandyControl, Double)] = []
    var place: SandyPlace?
    var prop: Int?, sign: Int?, hat: Int?
    var drawing: String?
    var speed: Double?
    /// Once, as the beat comes: thrown up, squashed, turned right round.
    var hop = 0.0, thump = 0.0, spin = 0.0

    func apply(to pose: inout SandyPose) {
        for (c, v) in numbers { pose[c] = v }
        if let place { pose.place = place }
        if let prop { pose.prop = prop }
        if let sign { pose.sign = sign }
        if let hat { pose.hat = hat }
        if let drawing { pose.drawing = drawing }
        if let speed { pose.speed = speed }
    }
}

/// A small movement that never stops.
struct SandyWave {
    enum Part: Equatable {
        case control(SandyControl)
        /// A hop on the spot, and a shiver.
        case bounce, shake
    }
    let part: Part
    let amount: Double, perSecond: Double, phase: Double

    func value(at t: Double) -> Double { amount * sin(2 * .pi * perSecond * t + phase) }
}

/// A mood, a small move or a scene.
struct SandyAct {
    let name: String
    let speed: Double
    let pose: SandyChange
    let beats: [(at: Double, set: SandyChange)]
    /// On the target, so they are smoothed; and quick ones laid on top of her, never smoothed.
    let waves: [SandyWave], buzz: [SandyWave]
    /// The seconds the quick ones run in; nil for all of it.
    let quick: ClosedRange<Double>?
    /// A mood goes round between these seconds for as long as it lasts.
    let loop: ClosedRange<Double>?
    /// A move or a scene ends after this long, or never for a mood.
    let length: Double?
    /// The part of a move that repeats when it should last longer.
    let hold: ClosedRange<Double>?
    /// Where a mood goes on after a small move over it.
    let back: Double?
    /// Her voice drives the light, the head and the hands.
    let talks: Bool
    /// The second that shows it best, for a picture that does not move.
    let still: Double
}

/// A line she draws on her wall. `pen` 0 moves without drawing, 1 draws in light, 2 in green.
struct SandyDrawing {
    struct Point { let x: Double, y: Double; let pen: Int }
    let points: [Point]
    let length: Double

    init(points: [Point]) {
        self.points = points
        length = zip(points, points.dropFirst()).reduce(0) { $0 + hypot($1.1.x - $1.0.x, $1.1.y - $1.0.y) }
    }

    /// Where the pen is after `part` (0...1) of the way.
    func pen(at part: Double) -> (x: Double, y: Double) {
        var left = length * part
        for (a, b) in zip(points, points.dropFirst()) {
            let step = hypot(b.x - a.x, b.y - a.y)
            if left <= step {
                let k = step > 0 ? left / step : 1
                return (a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k)
            }
            left -= step
        }
        return points.last.map { ($0.x, $0.y) } ?? (0, 0)
    }
}

/// The table, read once.
struct SandyPoses {
    private(set) var rest = SandyPose()
    private(set) var moods: [String: SandyAct] = [:]
    private(set) var moves: [String: SandyAct] = [:]
    private(set) var scenes: [String: SandyAct] = [:]
    private(set) var drawings: [String: SandyDrawing] = [:]
    /// Where she stands to draw on her wall.
    let drawing: SandyPlace
    /// Parts with a speed of their own (eyes are quick, light is slow), nil for her act's.
    private(set) var speeds = [Double?](repeating: nil, count: SandyControl.count)
    /// Parts that stay between 0 and 1 however far their spring goes.
    private(set) var unit: [SandyControl] = []
    private(set) var idle: SandyAct

    static let shared: SandyPoses = {
        guard let url = Bundle.main.url(forResource: "sandy_poses", withExtension: "json"),
              let data = try? Data(contentsOf: url), let poses = SandyPoses(data) else {
            // The file is part of the app and a test reads every pose of it.
            fatalError("sandy_poses.json is missing or not a table of poses")
        }
        return poses
    }()

    init?(_ data: Data) {
        guard let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let reader = Reader(root), let drawing = reader.place("draw") else { return nil }
        self.drawing = drawing
        reader.change(root["rest"]).apply(to: &rest)
        for (name, v) in root["speeds"] as? [String: Double] ?? [:] {
            if let c = SandyControl.byName[name] { speeds[c.rawValue] = v }
        }
        unit = (root["unit"] as? [String] ?? []).compactMap { SandyControl.byName[$0] }
        for (name, points) in root["drawings"] as? [String: [[Double]]] ?? [:] {
            drawings[name] = SandyDrawing(points: points.filter { $0.count == 3 }.map {
                .init(x: $0[0], y: $0[1], pen: Int($0[2]))
            })
        }
        moods = reader.acts("moods")
        moves = reader.acts("moves")
        scenes = reader.acts("scenes")
        guard let idle = moods["idle"] else { return nil }
        self.idle = idle
    }

    /// A mood by its name on the wire; one this app does not know is her resting one.
    func mood(_ name: String) -> SandyAct { moods[name] ?? idle }

    /// A small move or a scene.
    func play(_ name: String) -> SandyAct? { moves[name] ?? scenes[name] }
}

/// Reads the table's own shape.
private struct Reader {
    let root: [String: Any]
    let places: [String: [Double]]
    let props: [String: Int], signs: [String: Int], hats: [String: Int]
    let breath: [SandyWave]

    init?(_ root: [String: Any]) {
        guard let places = root["places"] as? [String: [Double]],
              let props = root["props"] as? [String: Int],
              let signs = root["signs"] as? [String: Int],
              let hats = root["hats"] as? [String: Int] else { return nil }
        self.root = root
        self.places = places
        self.props = props
        self.signs = signs
        self.hats = hats
        breath = Self.waves(root["breath"])
    }

    func place(_ name: String) -> SandyPlace? { places[name].map { SandyPlace(x: $0[0], z: $0[1]) } }

    func acts(_ key: String) -> [String: SandyAct] {
        let rows = root[key] as? [String: [String: Any]] ?? [:]
        return Dictionary(uniqueKeysWithValues: rows.map { ($0.key, act($0.key, $0.value)) })
    }

    private func act(_ name: String, _ row: [String: Any]) -> SandyAct {
        let beats = (row["beats"] as? [[String: Any]] ?? []).map {
            (at: $0["at"] as? Double ?? 0, set: change($0["set"]))
        }
        let length = row["len"] as? Double
        return SandyAct(name: name, speed: row["hz"] as? Double ?? 2, pose: change(row["pose"]), beats: beats,
                        waves: row["waves"].map(Self.waves) ?? (length == nil ? [] : breath),
                        buzz: Self.waves(row["buzz"]), quick: Self.range(row["quick"]),
                        loop: Self.range(row["loop"]), length: length, hold: Self.range(row["hold"]),
                        back: row["back"] as? Double, talks: row["talks"] as? Bool ?? false,
                        still: row["still"] as? Double ?? 0)
    }

    func change(_ any: Any?) -> SandyChange {
        var out = SandyChange()
        for (key, value) in any as? [String: Any] ?? [:] {
            if let name = value as? String {
                word(key, name, into: &out)
            } else if let hand = value as? [Double] {
                for (i, v) in hand.enumerated() {
                    if let c = SandyControl.byName["\(key)\(i)"] { out.numbers.append((c, v)) }
                }
            } else if let v = value as? Double {
                number(key, v, into: &out)
            }
        }
        return out
    }

    private func word(_ key: String, _ name: String, into out: inout SandyChange) {
        switch key {
        case "place": out.place = place(name)
        case "prop": out.prop = props[name] ?? 0
        case "sign": out.sign = signs[name] ?? 0
        case "hat": out.hat = hats[name] ?? 0
        case "draw": out.drawing = name
        default: break
        }
    }

    private func number(_ key: String, _ v: Double, into out: inout SandyChange) {
        switch key {
        case "hz": out.speed = v
        case "hop": out.hop = v
        case "thump": out.thump = v
        case "spin": out.spin = v
        default: if let c = SandyControl.byName[key] { out.numbers.append((c, v)) }
        }
    }

    private static func waves(_ any: Any?) -> [SandyWave] {
        (any as? [[Any]] ?? []).compactMap { row in
            guard row.count == 4, let name = row[0] as? String, let amount = row[1] as? Double,
                  let perSecond = row[2] as? Double, let phase = row[3] as? Double else { return nil }
            let part: SandyWave.Part
            switch name {
            case "bounce": part = .bounce
            case "shake": part = .shake
            default:
                guard let c = SandyControl.byName[name] else { return nil }
                part = .control(c)
            }
            return SandyWave(part: part, amount: amount, perSecond: perSecond, phase: phase)
        }
    }

    private static func range(_ any: Any?) -> ClosedRange<Double>? {
        guard let r = any as? [Double], r.count == 2, r[0] <= r[1] else { return nil }
        return r[0]...r[1]
    }
}
