import Foundation

// The radio (`api/radio_api.py`, behind the `radio` switch): what plays now, the bar's buttons
// (through the same function as Sandy's `radio_control`), a station the phone found dead, and the
// owner's health page. What the phone plays comes as a `RadioCommand`, from a chat reply
// (`result["radio"]`), a call's `{"type":"radio"}` frame, or these routes.

/// A station as the server hands it: its main link and the backups to try in order.
struct RadioStation: Codable, Equatable {
    let uuid: String
    let name: String
    let url: String
    let backups: [String]

    init(uuid: String, name: String, url: String, backups: [String] = []) {
        self.uuid = uuid
        self.name = name
        self.url = url
        self.backups = backups
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        uuid = try c.decodeIfPresent(String.self, forKey: .uuid) ?? ""
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        url = try c.decodeIfPresent(String.self, forKey: .url) ?? ""
        backups = try c.decodeIfPresent([String].self, forKey: .backups) ?? []
    }

    /// Every link to try, the main one first: https, and plain http too (the owner's decision,
    /// 9 Dec 2026: stations such as Monte Carlo Doualiya), which Info.plist lets through for media
    /// only (`NSAllowsArbitraryLoadsForMedia`). No other scheme is ever played.
    var links: [URL] {
        ([url] + backups).compactMap { URL(string: $0) }
            .filter { ["https", "http"].contains($0.scheme?.lowercased() ?? "") }
    }
}

/// What the phone does (`tools_radio.payload`): play, next, stop, gain or sleep, where, the row's
/// revision, the station, its level (0–100) and when the sleep timer ends.
struct RadioCommand: Decodable, Equatable {
    let action: String
    let place: String
    let rev: Int
    let station: RadioStation?
    let gain: Int
    let stopAt: Date?

    enum CodingKeys: String, CodingKey {
        case action, rev, station, gain
        case place = "where"
        case stopAt = "stop_at"
    }

    init(action: String, place: String = "phone", rev: Int = 0, station: RadioStation? = nil,
         gain: Int = 50, stopAt: Date? = nil) {
        self.action = action
        self.place = place
        self.rev = rev
        self.station = station
        self.gain = gain
        self.stopAt = stopAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        place = try c.decodeIfPresent(String.self, forKey: .place) ?? "phone"
        rev = try c.decodeIfPresent(Int.self, forKey: .rev) ?? 0
        let station = try c.decodeIfPresent(RadioStation.self, forKey: .station)
        self.station = (station?.url.isEmpty ?? true) ? nil : station
        gain = try c.decodeIfPresent(Int.self, forKey: .gain) ?? 50
        stopAt = radioDate(try c.decodeIfPresent(String.self, forKey: .stopAt))
    }

    /// From the loose JSON of a chat reply or a call's frame.
    static func from(_ any: Any?) -> RadioCommand? {
        guard let dict = any as? [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: dict) else { return nil }
        return try? JSONDecoder().decode(RadioCommand.self, from: data)
    }
}

/// The server's ISO time (microseconds and all) as a date.
func radioDate(_ iso: String?) -> Date? {
    guard let iso, !iso.isEmpty else { return nil }
    let plain = iso.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
    return ISO8601DateFormatter().date(from: plain)
}

struct RadioNow: Decodable {
    let now: RadioCommand?
}

/// A button's or an event's answer: Sandy's line, and what the phone does next.
struct RadioOutcome: Decodable {
    let ok: Bool
    let reply: String
    let radio: RadioCommand?

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
        reply = try c.decodeIfPresent(String.self, forKey: .reply) ?? ""
        radio = try c.decodeIfPresent(RadioCommand.self, forKey: .radio)
    }

    enum CodingKeys: String, CodingKey { case ok, reply, radio }
}

/// One curated station's health on the owner's page, and its backup's.
struct RadioHealthRow: Decodable, Identifiable, Hashable {
    struct Link: Decodable, Hashable {
        let ok: Bool?
        let benched: Bool
        let failsInRow: Int
        let phoneDead: Int
        let codec: String

        enum CodingKeys: String, CodingKey {
            case ok, benched, codec
            case failsInRow = "fails_in_row"
            case phoneDead = "phone_dead"
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            ok = try c.decodeIfPresent(Bool.self, forKey: .ok)
            benched = try c.decodeIfPresent(Bool.self, forKey: .benched) ?? false
            failsInRow = try c.decodeIfPresent(Int.self, forKey: .failsInRow) ?? 0
            phoneDead = try c.decodeIfPresent(Int.self, forKey: .phoneDead) ?? 0
            codec = try c.decodeIfPresent(String.self, forKey: .codec) ?? ""
        }
    }

    let uuid: String
    let mood: String
    let name: String
    let link: Link
    let backup: Link

    var id: String { uuid }

    enum CodingKeys: String, CodingKey { case uuid, mood, name, backup }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        uuid = try c.decode(String.self, forKey: .uuid)
        mood = try c.decodeIfPresent(String.self, forKey: .mood) ?? ""
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        link = try Link(from: decoder)
        backup = try c.decode(Link.self, forKey: .backup)
    }
}

private struct RadioHealthPage: Decodable { let stations: [RadioHealthRow] }

private struct RadioButton: Encodable {
    let action: String
    let value: Int?
    let minutes: Int?
}

private struct RadioEvent: Encodable {
    let event: String
    let uuid: String
}

/// What the player needs from the server; `APIClient` is it, a test gives its own.
@MainActor
protocol RadioServer: AnyObject {
    func radioNow() async throws -> RadioCommand?
    func radioDead(uuid: String) async throws -> RadioOutcome
}

extension APIClient: RadioServer {
    func radioNow() async throws -> RadioCommand? {
        let r: RadioNow = try await fetch("/api/radio/now")
        return r.now
    }

    /// A bar button: stop, next, louder, quieter, volume, sleep, sleep_cancel, favorite_*.
    func radio(_ action: String, value: Int? = nil, minutes: Int? = nil) async throws -> RadioOutcome {
        try await fetch("/api/radio", method: "POST",
                        body: RadioButton(action: action, value: value, minutes: minutes))
    }

    /// Every link of a station failed on the phone: its health row learns it, and the server
    /// hands back the next station while this one plays here.
    func radioDead(uuid: String) async throws -> RadioOutcome {
        try await fetch("/api/radio/event", method: "POST", body: RadioEvent(event: "dead", uuid: uuid))
    }

    func ownerRadioHealth() async throws -> [RadioHealthRow] {
        let r: RadioHealthPage = try await fetch("/api/owner/radio/health")
        return r.stations
    }

    /// The health check, now, in the background (202).
    func ownerRadioCheck() async throws {
        try await send("/api/owner/radio/check", method: "POST")
    }
}
