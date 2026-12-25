import Foundation

// The hub (`api/hub_api.py`, behind the `hub` switch): what came in (task results, background
// work), what is drafted (a skill, a fill), and what waits for his answer (a held question, a
// routine). A question is answered here; the others through their own routes.

struct HubItem: Decodable, Identifiable, Hashable {
    /// result, job, robot_news, skill, fill, question, suggestion.
    let kind: String
    let id: String
    let title: String
    let line: String
    let at: String
    /// What can be done with it: yes/no, open, seen, activate/delete, accept/refuse.
    let actions: [String]
    /// A question's conversation and the nonce that answers it once.
    let thread: String?
    let nonce: String?
    let expiresAt: String?
    /// Its yes takes something away or sends it out: the app asks once more first.
    let destructive: Bool
    /// A task result's task.
    let task: String?
    /// A finished job's comparison and links, as the chat shows them (buttons never kept).
    let parts: [ChatPart]

    enum CodingKeys: String, CodingKey {
        case kind, id, title, line, at, actions, thread, nonce, destructive, task, parts
        case expiresAt = "expires_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = try c.decode(String.self, forKey: .kind)
        id = try c.decode(String.self, forKey: .id)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        line = try c.decodeIfPresent(String.self, forKey: .line) ?? ""
        at = try c.decodeIfPresent(String.self, forKey: .at) ?? ""
        actions = try c.decodeIfPresent([String].self, forKey: .actions) ?? []
        thread = try c.decodeIfPresent(String.self, forKey: .thread)
        nonce = try c.decodeIfPresent(String.self, forKey: .nonce)
        expiresAt = try c.decodeIfPresent(String.self, forKey: .expiresAt)
        destructive = try c.decodeIfPresent(Bool.self, forKey: .destructive) ?? false
        task = try c.decodeIfPresent(String.self, forKey: .task)
        parts = (try? c.decodeIfPresent(KeptParts.self, forKey: .parts))?.parts ?? []
    }

    /// Unique across the sections: a question's id is its thread, which a job can share.
    var key: String { kind + ":" + id }

    var date: Date? { NotificationManager.parseISO(at) }
    var expires: Date? { NotificationManager.parseISO(expiresAt) }
}

struct HubPage: Decodable, Equatable {
    var results: [HubItem]
    var drafts: [HubItem]
    var waiting: [HubItem]
    var count: Int

    static let empty = HubPage(results: [], drafts: [], waiting: [], count: 0)
}

/// What Sandy said to his answer, and whether she waits on another.
struct HubAnswer: Decodable {
    let reply: String
    let pending: Bool
}

private struct HubAnswerBody: Encodable {
    let thread: String
    let nonce: String
    let said: String
}

private struct RobotNewsBody: Encodable {
    let version: String
}

extension APIClient {
    func hub() async throws -> HubPage {
        try await fetch("/api/hub")
    }

    /// `said` is "yes" or "no". A question no longer there comes back as `question_gone` (409).
    func answerHub(thread: String, nonce: String, said: String) async throws -> HubAnswer {
        try await fetch("/api/hub/answer", method: "POST",
                        body: HubAnswerBody(thread: thread, nonce: nonce, said: said))
    }

    /// He read what is new after his robot updated itself: its card goes everywhere.
    func markRobotNewsSeen(version: String) async throws {
        try await send("/api/robot/news/seen", method: "POST", body: RobotNewsBody(version: version))
    }
}
