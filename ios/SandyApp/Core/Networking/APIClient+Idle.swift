import Foundation

// Her moves between tasks (`api/idle_api.py`, behind the `idle_life` switch): on or off, how
// often, her moves as she talks, quiet for a while, the moves with which are unlocked, a move now, his birthday and his
// way home. The chat and the call reach the same settings (`idle_moves`), so every place agrees.

struct IdleSettings: Decodable, Equatable {
    let on: Bool
    /// Her moves as she talks in the chat and on the call (`face_move`); his to turn off on their own.
    let talk: Bool
    let pace: String
    let paces: [String]
    let mutedUntil: Date?
    let birthday: Birthday?
    let coming: Coming?
    let days: Int
    let robot: Bool
    let moves: [Move]
    /// Her moments he can try now (`/api/idle/try`), in the server's order.
    let moments: [String]

    struct Birthday: Codable, Equatable {
        let month: Int
        let day: Int
    }

    struct Coming: Decodable, Equatable {
        let eta: Date?
    }

    struct Move: Decodable, Equatable, Identifiable, Hashable {
        let name: String
        let label: String
        let day: Int
        let unlocked: Bool
        var id: String { name }
    }

    enum CodingKeys: String, CodingKey {
        case on, talk, pace, paces, birthday, coming, days, robot, moves, moments
        case mutedUntil = "muted_until"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        on = try c.decodeIfPresent(Bool.self, forKey: .on) ?? true
        talk = try c.decodeIfPresent(Bool.self, forKey: .talk) ?? true
        pace = try c.decodeIfPresent(String.self, forKey: .pace) ?? "always"
        paces = try c.decodeIfPresent([String].self, forKey: .paces) ?? ["calm", "normal", "lively", "always"]
        mutedUntil = IdleSettings.date(try c.decodeIfPresent(String.self, forKey: .mutedUntil))
        birthday = try c.decodeIfPresent(Birthday.self, forKey: .birthday)
        coming = try c.decodeIfPresent(ComingRaw.self, forKey: .coming).map { Coming(eta: IdleSettings.date($0.eta)) }
        days = try c.decodeIfPresent(Int.self, forKey: .days) ?? 0
        robot = try c.decodeIfPresent(Bool.self, forKey: .robot) ?? false
        moves = try c.decodeIfPresent([Move].self, forKey: .moves) ?? []
        moments = try c.decodeIfPresent([String].self, forKey: .moments) ?? []
    }

    private struct ComingRaw: Decodable { let eta: String? }

    /// The server's ISO times, with or without fractions of a second.
    static func date(_ raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: raw) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: raw)
    }

    /// Her own moves play now: on, and not quiet till later.
    func moving(at now: Date = Date()) -> Bool {
        on && !(mutedUntil.map { $0 > now } ?? false)
    }
}

struct IdleOutcome: Decodable {
    let ok: Bool
    let reply: String?
    let move: String?
}

private struct IdleChange: Encodable {
    var on: Bool?
    var pace: String?
    var muteMinutes: Int?
    var unmute: Bool?
    var talk: Bool?

    enum CodingKeys: String, CodingKey {
        case on, pace, unmute, talk
        case muteMinutes = "mute_minutes"
    }
}

private struct IdlePlay: Encodable { let move: String? }
private struct IdleTry: Encodable { let moment: String }
private struct IdleComing: Encodable { let state: String; let minutes: Int? }

extension APIClient {
    func idleSettings() async throws -> IdleSettings {
        try await fetch("/api/idle")
    }

    func setIdle(on: Bool? = nil, pace: String? = nil, muteMinutes: Int? = nil,
                 unmute: Bool? = nil, talk: Bool? = nil) async throws -> IdleSettings {
        try await fetch("/api/idle", method: "PATCH",
                        body: IdleChange(on: on, pace: pace, muteMinutes: muteMinutes, unmute: unmute,
                                         talk: talk))
    }

    func playIdleMove(_ move: String?) async throws -> IdleOutcome {
        try await fetch("/api/idle/play", method: "POST", body: IdlePlay(move: move))
    }

    func tryIdleMoment(_ moment: String) async throws -> IdleOutcome {
        try await fetch("/api/idle/try", method: "POST", body: IdleTry(moment: moment))
    }

    func setIdleBirthday(month: Int, day: Int) async throws -> IdleOutcome {
        try await fetch("/api/idle/birthday", method: "PUT", body: IdleSettings.Birthday(month: month, day: day))
    }

    func forgetIdleBirthday() async throws -> IdleOutcome {
        try await fetch("/api/idle/birthday", method: "DELETE")
    }

    func setIdleComing(_ state: String, minutes: Int? = nil) async throws -> IdleOutcome {
        try await fetch("/api/idle/coming", method: "POST", body: IdleComing(state: state, minutes: minutes))
    }
}
