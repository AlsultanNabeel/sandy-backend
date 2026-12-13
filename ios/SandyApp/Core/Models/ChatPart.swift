import Foundation

/// A piece shown under one of Sandy's replies (`parts` on the stream's `done` event, behind the
/// server's `chat_parts` switch): a note, a chart, a link or a button. The server already checks
/// each shape; the app checks again and drops what it cannot show (a part of a type it does not
/// know, a key missing, a link that is not https) without touching the rest, so a newer server or
/// a bad part never breaks a reply. No `parts` at all reads as none: the chat looks as before.
enum ChatPart: Hashable {
    case callout(tone: Tone, text: String)
    case chart(ChatChart)
    case link(url: URL, title: String?, site: String?)
    /// «تراجع» for what the reply did: `POST /api/undo` with its turn.
    case undo(label: String, turn: String)
    /// A button that sends `text` as his own message («اه» / «لا» to a held question).
    case send(label: String, text: String)

    enum Tone: String { case info, warn, done }

    /// More than the server ever sends (8): a runaway list never fills the screen.
    static let limit = 8

    /// The parts of a reply, from the decoded JSON of the event: whatever is not an array of
    /// parts is none, and each part that does not read is skipped alone.
    static func list(_ value: Any?) -> [ChatPart] {
        guard let items = value as? [Any] else { return [] }
        return Array(items.compactMap { item -> ChatPart? in
            guard let dict = item as? [String: Any], JSONSerialization.isValidJSONObject(dict),
                  let data = try? JSONSerialization.data(withJSONObject: dict) else { return nil }
            return try? JSONDecoder().decode(ChatPart.self, from: data)
        }.prefix(limit))
    }

    /// A button: it does something, so it is not kept in the history (a «yes» or an undo from
    /// days ago must not come back with the conversation).
    var isAction: Bool {
        switch self {
        case .undo, .send: return true
        default: return false
        }
    }

    var isUndo: Bool {
        if case .undo = self { return true }
        return false
    }

    /// An https link with a real host and no login in it («https://bank.com@evil.io» reads as
    /// bank.com), else nil.
    static func safeURL(_ text: String?) -> URL? {
        guard let text, text.count <= 2048, !text.contains(where: \.isWhitespace),
              let url = URL(string: text), url.scheme?.lowercased() == "https",
              let host = url.host, host.contains("."), url.user == nil, url.password == nil
        else { return nil }
        return url
    }
}

/// A chart under a reply: bars or a line over 2 to 12 named values.
struct ChatChart: Hashable, Codable {
    enum Kind: String, Codable { case bar, line }

    struct Point: Hashable, Codable {
        let label: String
        let value: Double
    }

    let kind: Kind
    let title: String
    var unit: String?
    let points: [Point]
}

extension ChatPart: Codable {
    private enum Keys: String, CodingKey {
        case type, tone, text, kind, title, unit, points, url, site, label, turn
        case action = "do"
    }

    private struct Unreadable: Error {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        // `try?` on each key: a key of the wrong type is a missing key, never a thrown reply.
        func text(_ key: Keys) -> String? {
            let value = (try? c.decodeIfPresent(String.self, forKey: key))?
                .trimmingCharacters(in: .whitespacesAndNewlines)
            return value?.isEmpty == false ? value : nil
        }
        switch text(.type) {
        case "callout":
            guard let tone = text(.tone).flatMap(Tone.init(rawValue:)), let body = text(.text)
            else { throw Unreadable() }
            self = .callout(tone: tone, text: body)
        case "chart":
            guard let kind = text(.kind).flatMap(ChatChart.Kind.init(rawValue:)), let title = text(.title),
                  let points = try? c.decode([ChatChart.Point].self, forKey: .points),
                  (2...12).contains(points.count),
                  points.allSatisfy({ $0.value.isFinite && !$0.label.isEmpty })
            else { throw Unreadable() }
            self = .chart(ChatChart(kind: kind, title: title, unit: text(.unit), points: points))
        case "link":
            guard let url = ChatPart.safeURL(text(.url)) else { throw Unreadable() }
            self = .link(url: url, title: text(.title), site: text(.site))
        case "action":
            guard let label = text(.label) else { throw Unreadable() }
            switch text(.action) {
            case "undo":
                guard let turn = text(.turn) else { throw Unreadable() }
                self = .undo(label: label, turn: turn)
            case "send":
                guard let said = text(.text) else { throw Unreadable() }
                self = .send(label: label, text: said)
            default:
                throw Unreadable()
            }
        default:
            throw Unreadable()
        }
    }

    /// The server's own shape, so a part kept on the phone reads back the same way.
    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        switch self {
        case .callout(let tone, let text):
            try c.encode("callout", forKey: .type)
            try c.encode(tone.rawValue, forKey: .tone)
            try c.encode(text, forKey: .text)
        case .chart(let chart):
            try c.encode("chart", forKey: .type)
            try c.encode(chart.kind, forKey: .kind)
            try c.encode(chart.title, forKey: .title)
            try c.encodeIfPresent(chart.unit, forKey: .unit)
            try c.encode(chart.points, forKey: .points)
        case .link(let url, let title, let site):
            try c.encode("link", forKey: .type)
            try c.encode(url.absoluteString, forKey: .url)
            try c.encodeIfPresent(title, forKey: .title)
            try c.encodeIfPresent(site, forKey: .site)
        case .undo(let label, let turn):
            try c.encode("action", forKey: .type)
            try c.encode("undo", forKey: .action)
            try c.encode(label, forKey: .label)
            try c.encode(turn, forKey: .turn)
        case .send(let label, let text):
            try c.encode("action", forKey: .type)
            try c.encode("send", forKey: .action)
            try c.encode(label, forKey: .label)
            try c.encode(text, forKey: .text)
        }
    }
}

/// The parts the history keeps, read so a bad one drops alone and a `parts` that is not a list
/// is none: the conversation itself always opens.
struct KeptParts: Decodable {
    let parts: [ChatPart]

    init(from decoder: Decoder) {
        let items = (try? decoder.singleValueContainer().decode([Lossy?].self)) ?? []
        parts = Array(items.compactMap { $0?.part }.filter { !$0.isAction }.prefix(ChatPart.limit))
    }

    private struct Lossy: Decodable {
        let part: ChatPart?
        init(from decoder: Decoder) { part = try? ChatPart(from: decoder) }
    }
}
