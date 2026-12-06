import Foundation

// The Skills screen (`api/skills_api.py`, behind the `skills` switch): the ways of doing things
// Sandy learned with him, their versions, and his permission for a draft to turn on by itself.

/// The server's ISO time (microseconds and all) as a date.
private func skillDate(_ iso: String?) -> Date? {
    guard let iso, !iso.isEmpty else { return nil }
    let plain = iso.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
    return ISO8601DateFormatter().date(from: plain)
}

/// One skill in the list: its state, current version, the tools its steps use in people's words,
/// and how many of its steps cannot run here.
struct Skill: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let description: String
    var status: String
    let version: Int
    let successes: Int
    let lastUsedAt: String
    let activatedBy: String?
    let tools: [String]
    let blocked: Int

    static let draft = "draft", active = "active", paused = "paused"

    var lastUsed: Date? { skillDate(lastUsedAt) }

    enum CodingKeys: String, CodingKey {
        case id, name, description, status, version, successes, tools, blocked
        case lastUsedAt = "last_used_at", activatedBy = "activated_by"
    }
}

/// One step: its words, the tool in people's words, and whether it cannot run here.
struct SkillStep: Decodable, Hashable {
    let text: String
    let toolSaid: String
    let blocked: Bool

    enum CodingKeys: String, CodingKey { case text, blocked, toolSaid = "tool_said" }
}

/// A version's words (the current one, or an older one read only).
struct SkillWords: Decodable, Hashable {
    let version: Int
    let description: String
    let whenToUse: String
    let pitfalls: [String]
    let check: String
    let steps: [SkillStep]

    enum CodingKeys: String, CodingKey {
        case version, description, pitfalls, check, steps
        case whenToUse = "when_to_use"
    }
}

/// A kept version: when, by whom (sandy | screen), why (new | edit | restore).
struct SkillVersion: Decodable, Identifiable, Hashable {
    let version: Int
    let at: String
    let author: String?
    let reason: String?
    let restoredFrom: Int?

    var id: Int { version }
    var date: Date? { skillDate(at) }

    enum CodingKeys: String, CodingKey { case version, at, author, reason, restoredFrom = "restored_from" }
}

/// The skill whole: its row, its current words and its versions, newest first.
struct SkillDetail: Decodable, Hashable {
    let skill: Skill
    let words: SkillWords
    let versions: [SkillVersion]

    enum CodingKeys: String, CodingKey { case versions }

    init(from decoder: Decoder) throws {
        skill = try Skill(from: decoder)
        words = try SkillWords(from: decoder)
        versions = (try? decoder.container(keyedBy: CodingKeys.self)
            .decode([SkillVersion].self, forKey: .versions)) ?? []
    }
}

private struct SkillsResponse: Decodable { let skills: [Skill]; let auto: Bool }
private struct SkillRollback: Encodable { let version: Int }
private struct SkillSettings: Codable { let auto: Bool }

extension APIClient {
    /// His skills and whether a draft may turn on by itself.
    func skills() async throws -> (skills: [Skill], auto: Bool) {
        let r: SkillsResponse = try await fetch("/api/skills")
        return (r.skills, r.auto)
    }

    func skill(id: String) async throws -> SkillDetail {
        try await fetch("/api/skills/\(URLEscape.segment(id))")
    }

    func skillVersion(id: String, version: Int) async throws -> SkillWords {
        try await fetch("/api/skills/\(URLEscape.segment(id))/versions/\(version)")
    }

    /// His button is his yes: a draft turned on.
    func activateSkill(id: String) async throws {
        try await send("/api/skills/\(URLEscape.segment(id))/activate", method: "POST")
    }

    func pauseSkill(id: String) async throws {
        try await send("/api/skills/\(URLEscape.segment(id))/pause", method: "POST")
    }

    func resumeSkill(id: String) async throws {
        try await send("/api/skills/\(URLEscape.segment(id))/resume", method: "POST")
    }

    /// A new version copied from `version`.
    func rollbackSkill(id: String, to version: Int) async throws {
        try await send("/api/skills/\(URLEscape.segment(id))/rollback", method: "POST",
                       body: SkillRollback(version: version))
    }

    func removeSkill(id: String) async throws {
        try await send("/api/skills/\(URLEscape.segment(id))", method: "DELETE")
    }

    func setSkillsAuto(_ on: Bool) async throws {
        try await send("/api/skills/settings", method: "PUT", body: SkillSettings(auto: on))
    }
}
