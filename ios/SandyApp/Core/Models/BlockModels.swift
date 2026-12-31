import Foundation

// The three blocks the server keeps (/api/entries, /api/items, /api/schedules) and
// the kinds table that describes them (/api/kinds). Every screen is built from these.

/// Any JSON value: a row's `data` differs per kind.
enum JSONValue: Codable, Hashable {
    case string(String), number(Double), bool(Bool), array([JSONValue])
    case object([String: JSONValue]), null

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() {
            self = .null
        } else if let b = try? c.decode(Bool.self) {
            self = .bool(b)
        } else if let n = try? c.decode(Double.self) {
            self = .number(n)
        } else if let s = try? c.decode(String.self) {
            self = .string(s)
        } else if let a = try? c.decode([JSONValue].self) {
            self = .array(a)
        } else {
            self = .object(try c.decode([String: JSONValue].self))
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let s): try c.encode(s)
        case .number(let n): try c.encode(n)
        case .bool(let b): try c.encode(b)
        case .array(let a): try c.encode(a)
        case .object(let o): try c.encode(o)
        case .null: try c.encodeNil()
        }
    }

    var number: Double? { if case .number(let n) = self { return n }; return nil }
}

enum BlockType: String, Codable {
    case log, list, schedule
}

struct BlockKind: Codable, Identifiable, Hashable {
    let name: String
    let block: BlockType
    let labels: [String: String]
    let icon: String
    let prefix: Bool?

    var id: String { block.rawValue + ":" + name }

    func label(_ lang: AppLang) -> String {
        labels[lang.rawValue] ?? labels["ar"] ?? name
    }
}

/// My Life's numbers: this month's spending, where it went, and the limit.
struct LifeStats: Codable, Hashable {
    var spent: Double
    /// This month's spending per category, and the monthly limit (0 = none).
    var byCategory: [String: Double]?
    var budget: Double?
    /// The ISO code he chose his spending to be counted in; "" or nil = none yet.
    var currency: String?
    /// Habit commitment up to yesterday, counted by the server (blocks/habits.py).
    var habitProgress: HabitProgress?

    enum CodingKeys: String, CodingKey {
        case spent, budget, currency
        case byCategory = "by_category"
        case habitProgress = "habit_progress"
    }

    /// His limit for a month, when he set one.
    var limit: Double? { budget.flatMap { $0 > 0 ? $0 : nil } }

    /// With expenses made on the phone since the numbers were counted. Months are Gregorian
    /// in the phone's zone, as the server counts them, whatever calendar the phone shows
    /// (`calendar` gives only the zone).
    func including(_ added: [LogEntry], now: Date = Date(), calendar: Calendar = .current) -> LifeStats {
        var out = self
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = calendar.timeZone
        for e in added where e.kind == "expense" && e.isIn(currency) {
            guard let at = NotificationManager.parseISO(e.at ?? ""),
                  cal.isDate(at, equalTo: now, toGranularity: .month) else { continue }
            out.spent += e.amount ?? 0
            out.byCategory?[e.category, default: 0] += e.amount ?? 0
        }
        return out
    }
}

/// Days on which every habit due was kept, and how many came in a row. The server counts
/// up to yesterday; today is added on the phone the moment the last habit is ticked.
struct HabitProgress: Codable, Hashable {
    let baseCommitted: Int
    let baseStreak: Int

    enum CodingKeys: String, CodingKey {
        case baseCommitted = "base_committed"
        case baseStreak = "base_streak"
    }

    func committed(todayComplete: Bool) -> Int { baseCommitted + (todayComplete ? 1 : 0) }
    func streak(todayComplete: Bool) -> Int { baseStreak + (todayComplete ? 1 : 0) }
}

struct LogEntry: Codable, Identifiable, Hashable {
    let id: String
    let kind: String
    var text: String
    var at: String?
    var data: [String: JSONValue]?
    /// Where it came in (chat, voice, robot, app, system); rows from before have none.
    var source: String?

    var amount: Double? { data?["amount"]?.number }

    /// The currency its amount is in; nil for one from before it was asked for.
    var currency: String? { code("currency") }

    /// What he handed over in another currency; its `amount` is that in his own, and is missing
    /// while the day's rate has not come.
    var paid: (amount: Double, currency: String)? {
        guard let amount = data?["paid"]?.number, let code = code("paid_currency") else { return nil }
        return (amount, code)
    }

    /// Whether its amount can be added to spending counted in `mine`.
    func isIn(_ mine: String?) -> Bool {
        guard let mine, !mine.isEmpty, let currency else { return true }
        return currency == mine
    }

    private func code(_ key: String) -> String? {
        if case .string(let code)? = data?[key], !code.isEmpty { return code }
        return nil
    }

    /// Expenses: food | transport | shopping | bills | fun | health | other.
    var category: String {
        if case .string(let c)? = data?["category"], !c.isEmpty { return c }
        return "other"
    }
}

struct ListItem: Codable, Identifiable, Hashable {
    let id: String
    let list: String
    var text: String
    var done: Bool
    var due: String?
    var priority: String?
    var data: [String: JSONValue]?
    /// When it was done (ISO); a done item stays in its list with it.
    var doneAt: String?
    /// When and where it came in, for the detail card's «where it came from».
    var createdAt: String?
    var source: String?

    enum CodingKeys: String, CodingKey {
        case id, list, text, done, due, priority, data, source
        case doneAt = "done_at"
        case createdAt = "created_at"
    }

    /// Tasks: daily | weekly | monthly, or nil for once.
    var repeatRule: String? {
        if case .string(let r)? = data?["repeat"], !r.isEmpty { return r }
        return nil
    }

    /// Habits: the weekdays it is kept on (1 = Sunday … 7 = Saturday); empty = every day.
    var habitDays: [Int] {
        guard case .array(let days)? = data?["days"] else { return [] }
        return days.compactMap { $0.number.map(Int.init) }
    }

    /// How many of it, when more than one («كمان حليب» adds to it), else nil.
    var quantity: Double? {
        guard let n = data?["qty"]?.number, n > 1 else { return nil }
        return n
    }

    /// The unit the quantity is in («كيلو»), when one was said.
    var unit: String? {
        if case .string(let u)? = data?["unit"], !u.isEmpty { return u }
        return nil
    }

    /// Habits: "HH:MM", when the phone reminds of it.
    var habitTime: String? {
        if case .string(let t)? = data?["time"], !t.isEmpty { return t }
        return nil
    }

    /// Habits: put away, with its days kept in the log, until he brings it back.
    var isArchived: Bool { data?["archived"] == .bool(true) }

    func isScheduled(on date: Date) -> Bool {
        guard !isArchived else { return false }
        return habitDays.isEmpty || habitDays.contains(Calendar.current.component(.weekday, from: date))
    }

    /// Tasks and shopping: the notes on it (a shared link is kept here), or nil when there are none.
    var notes: String? {
        guard case .string(let n)? = data?["notes"] else { return nil }
        let trimmed = n.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    /// The notes as shown under the task, with any web address a tappable link.
    var notesShown: AttributedString? {
        notes.map(Linked.text)
    }

    /// The lists whose rows carry notes (the kinds table declares `notes` as text on them).
    static let listsWithNotes: Set<String> = ["tasks", "shopping"]
}

/// What the edit sheet hands back for a list item.
struct ItemDraft {
    var text: String
    var due: Date?
    var important: Bool
    var repeatRule: String?
    var days: [Int] = []
    var time: String?
    /// Tasks: the notes as edited; nil when the sheet had no notes field (left as they were).
    var notes: String?

    /// `data` with the draft's notes: set, removed when emptied, kept when not edited.
    static func notes(_ draft: ItemDraft, into data: [String: JSONValue]) -> [String: JSONValue] {
        guard let edited = draft.notes else { return data }
        var out = data
        let trimmed = edited.trimmingCharacters(in: .whitespacesAndNewlines)
        out["notes"] = trimmed.isEmpty ? nil : .string(trimmed)
        return out
    }
}

struct ScheduleItem: Codable, Identifiable, Hashable {
    let id: String
    let kind: String
    var text: String
    var fireAt: String
    var recurrence: String?
    var status: String?
    var payload: [String: JSONValue]?
    /// When and where it came in, for the detail card's «where it came from».
    var createdAt: String?
    var source: String?

    /// Rings like an alarm (`payload.important`), not a quiet banner.
    var isAlarm: Bool { flag("important") }

    /// The alarm rings through a Focus and quiet hours; only when asked for (`payload.break_focus`).
    var breaksFocus: Bool { isAlarm && flag("break_focus") }

    private func flag(_ key: String) -> Bool {
        if case .bool(true)? = payload?[key] { return true }
        return false
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, text, recurrence, status, payload, source
        case fireAt = "fire_at"
        case createdAt = "created_at"
    }
}
