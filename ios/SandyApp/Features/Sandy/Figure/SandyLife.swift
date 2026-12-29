import Foundation

/// The small moves she plays by herself while she rests: one now and then, never the same twice
/// running. Any other mood is her answer to something, so nothing plays over it.
struct SandyLife {
    /// The moves that stay on her spot, so they show whole in the small round window too.
    static let moves = ["wink", "yawn", "stretch", "hum", "giggle", "side_eye", "sigh", "nod", "bounce", "wonder",
                        "crescent", "hiccup", "sneeze", "fly", "bubble"]
    static let every = 18.0...45.0

    private var due: Double?
    private var last = ""

    /// The move to begin at `time` (the rig's seconds), if one is due.
    mutating func move(at time: Double, act: SandyAct) -> String? {
        guard act.name == "idle" else {
            due = nil
            return nil
        }
        guard let due else {
            self.due = time + .random(in: Self.every)
            return nil
        }
        guard time >= due, let next = Self.moves.filter({ $0 != last }).randomElement() else { return nil }
        self.due = nil
        last = next
        return next
    }
}
