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
    /// His comparison: the items as columns, a row per criterion with its best cell marked.
    case compare(ChatCompare)
    /// «تراجع» for what the reply did: `POST /api/undo` with its turn.
    case undo(label: String, turn: String)
    /// A button that sends `text` as his own message («اه» / «لا» to a held question).
    case send(label: String, text: String)
    /// Connects an outside service she offered, by his own sign-in, then sends `text` to go on.
    case connect(label: String, service: String, text: String)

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
        case .undo, .send, .connect: return true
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

/// A comparison under a reply (`compare` part): what was compared, a row per criterion with one
/// value per item and the stronger one marked when the table bolded it, and its sources.
struct ChatCompare: Hashable, Codable {
    struct Row: Hashable, Codable {
        let label: String
        let values: [String]
        /// The item whose value is the best on this row.
        var best: Int?
    }

    struct Source: Hashable, Codable {
        let url: URL
        var site: String?
    }

    let title: String
    var summary: String?
    let items: [String]
    let rows: [Row]
    var sources: [Source]

    /// The reply's own words without the Markdown table the card already shows (the server keeps
    /// the table in the text for clients that do not draw the card).
    static func withoutTable(_ text: String) -> String {
        var lines = text.components(separatedBy: "\n")
        guard let start = lines.firstIndex(where: { $0.trimmingCharacters(in: .whitespaces).hasPrefix("|") })
        else {
            // Folded onto one line (a hub item's words): the table starts at its first bar.
            guard let bar = text.range(of: "|") else { return text }
            return String(text[..<bar.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        var end = start
        while end < lines.count, lines[end].trimmingCharacters(in: .whitespaces).hasPrefix("|") { end += 1 }
        lines.removeSubrange(start..<end)
        return lines.joined(separator: "\n")
            .replacingOccurrences(of: #"\n{3,}"#, with: "\n\n", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

extension Array where Element == ChatPart {
    var compare: ChatCompare? {
        for part in self { if case .compare(let c) = part { return c } }
        return nil
    }

    /// The words to show above these parts: without the table when a comparison card draws it.
    func shownText(_ text: String) -> String {
        compare == nil ? text : ChatCompare.withoutTable(text)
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
        case type, tone, text, kind, title, unit, points, url, site, label, turn, summary, items, rows, sources
        case service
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
        case "compare":
            self = try Self.compare(c, text)
        case "action":
            self = try Self.action(text)
        default:
            throw Unreadable()
        }
    }

    /// A table of two to four things side by side; a best column out of range is dropped.
    private static func compare(_ c: KeyedDecodingContainer<Keys>, _ text: (Keys) -> String?) throws -> ChatPart {
        guard let title = text(.title),
              let items = try? c.decode([String].self, forKey: .items), (2...4).contains(items.count),
              items.allSatisfy({ !$0.trimmingCharacters(in: .whitespaces).isEmpty }),
              let rows = try? c.decode([ChatCompare.Row].self, forKey: .rows), (1...12).contains(rows.count),
              rows.allSatisfy({ $0.values.count == items.count && !$0.label.isEmpty })
        else { throw Unreadable() }
        let checked = rows.map { row -> ChatCompare.Row in
            var r = row
            if let best = r.best, !(0..<items.count).contains(best) { r.best = nil }
            return r
        }
        struct RawSource: Decodable { let url: String?; let site: String? }
        let raw: [RawSource] = (try? c.decodeIfPresent([RawSource].self, forKey: .sources)) ?? []
        let sources = raw.compactMap { s -> ChatCompare.Source? in
            guard let url = ChatPart.safeURL(s.url) else { return nil }
            return ChatCompare.Source(url: url, site: s.site?.isEmpty == false ? s.site : nil)
        }
        return .compare(ChatCompare(title: title, summary: text(.summary), items: items,
                                    rows: checked, sources: Array(sources.prefix(6))))
    }

    /// A button under the reply: take back what it did, send a line, or connect a service.
    private static func action(_ text: (Keys) -> String?) throws -> ChatPart {
        guard let label = text(.label) else { throw Unreadable() }
        switch text(.action) {
        case "undo":
            guard let turn = text(.turn) else { throw Unreadable() }
            return .undo(label: label, turn: turn)
        case "send":
            guard let said = text(.text) else { throw Unreadable() }
            return .send(label: label, text: said)
        case "connect":
            guard let service = text(.service), let said = text(.text) else { throw Unreadable() }
            return .connect(label: label, service: service, text: said)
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
        case .compare(let compare):
            try c.encode("compare", forKey: .type)
            try c.encode(compare.title, forKey: .title)
            try c.encodeIfPresent(compare.summary, forKey: .summary)
            try c.encode(compare.items, forKey: .items)
            try c.encode(compare.rows, forKey: .rows)
            if !compare.sources.isEmpty { try c.encode(compare.sources, forKey: .sources) }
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
        case .connect(let label, let service, let text):
            try c.encode("action", forKey: .type)
            try c.encode("connect", forKey: .action)
            try c.encode(label, forKey: .label)
            try c.encode(service, forKey: .service)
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
