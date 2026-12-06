import Foundation

// The Rules and Suggestions screens (`api/learning_api.py`): his rules, behind the `rules`
// switch, and what Sandy offers to do on her own, behind the `routines` switch.

/// One of his rules: words she goes by in every reply, on (`active`) or paused.
struct LearnedRule: Decodable, Identifiable, Hashable {
    let id: String
    var text: String
    let lang: String
    var status: String
    let createdAt: String
    let updatedAt: String

    var paused: Bool { status == "paused" }
    var date: Date? { ruleDate(createdAt) }

    enum CodingKeys: String, CodingKey {
        case id, text, lang, status
        case createdAt = "created_at", updatedAt = "updated_at"
    }
}

/// A change from the screen; what is nil stays as it is.
struct RuleChange: Encodable, Equatable {
    var text: String?
    var status: String?
}

/// What Sandy offers to do on her own: its question in her own words, how often and when,
/// where it stands (new, offered, refused, accepted, dropped, expired) and how many times he
/// did it.
struct Suggestion: Decodable, Identifiable, Hashable {
    let id: String
    let text: String
    let cadence: String?
    let weekday: Int?
    let at: String?
    var status: String
    let seen: Int

    /// Still his to answer here.
    var open: Bool { ["new", "offered", "refused"].contains(status) }
    var done: Bool { status == "accepted" }
    var unwanted: Bool { status == "dropped" }
}

/// How many were offered today, of the day's cap.
struct SuggestionsToday: Decodable, Equatable {
    let offered: Int
    let max: Int
}

/// His weekly summary: on, its day (1 Sunday … 7 Saturday) and its time ("HH:MM", his clock).
struct WeeklySummary: Codable, Equatable {
    var on: Bool
    var weekday: Int?
    var at: String?

    static let off = WeeklySummary(on: false, weekday: nil, at: nil)
}

struct SuggestionsPage: Decodable {
    let suggestions: [Suggestion]
    let today: SuggestionsToday
    /// Absent from a server without it: off.
    let weekly: WeeklySummary?
}

/// His yes, done: Sandy's own reply about what was set up.
struct SuggestionAccepted: Decodable {
    let ok: Bool
    let reply: String?
}

/// The server's ISO time (microseconds and all) as a date.
private func ruleDate(_ iso: String) -> Date? {
    let plain = iso.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
    return ISO8601DateFormatter().date(from: plain)
}

private struct RulesResponse: Decodable { let rules: [LearnedRule]; let max: Int }
private struct RuleResponse: Decodable { let rule: LearnedRule }
private struct RuleBody: Encodable { let text: String }
private struct RefuseBody: Encodable { let never: Bool }
private struct RefuseResponse: Decodable { let status: String? }
private struct WeeklyResponse: Decodable { let weekly: WeeklySummary }

extension APIClient {
    /// His rules, the newest first, and how many he may keep.
    func learnedRules() async throws -> (rules: [LearnedRule], max: Int) {
        let r: RulesResponse = try await fetch("/api/rules")
        return (r.rules, r.max)
    }

    /// The rule as kept; the one already kept when the words are the same.
    func addRule(_ text: String) async throws -> LearnedRule {
        let r: RuleResponse = try await fetch("/api/rules", method: "POST", body: RuleBody(text: text))
        return r.rule
    }

    func changeRule(id: String, change: RuleChange) async throws -> LearnedRule {
        let r: RuleResponse = try await fetch("/api/rules/\(URLEscape.segment(id))", method: "PATCH",
                                              body: change)
        return r.rule
    }

    func removeRule(id: String) async throws {
        try await send("/api/rules/\(URLEscape.segment(id))", method: "DELETE")
    }

    func suggestions() async throws -> SuggestionsPage {
        try await fetch("/api/suggestions")
    }

    /// His yes: the same as in the chat; what she set up, in her words.
    func acceptSuggestion(id: String) async throws -> SuggestionAccepted {
        try await fetch("/api/suggestions/\(URLEscape.segment(id))/accept", method: "POST")
    }

    /// His weekly summary set, moved or turned off; what the server kept.
    func setWeeklySummary(_ weekly: WeeklySummary) async throws -> WeeklySummary {
        let r: WeeklyResponse = try await fetch("/api/suggestions/weekly", method: "PUT", body: weekly)
        return r.weekly
    }

    /// His no (`never`: never again); where it stands now.
    func refuseSuggestion(id: String, never: Bool) async throws -> String? {
        let r: RefuseResponse = try await fetch("/api/suggestions/\(URLEscape.segment(id))/refuse",
                                                method: "POST", body: RefuseBody(never: never))
        return r.status
    }
}
