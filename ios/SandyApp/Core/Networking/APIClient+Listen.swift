import Foundation

// His listening sessions (`api/listen_api.py`, behind the `listen` switch): what she heard while
// silent on a call, with the summary kept on it. Saving, dropping and adding its tasks go through
// her own tools; a refusal comes back as `ok` false with her words.

struct ListenSession: Decodable, Identifiable, Hashable {
    let id: String
    let status: String
    let channel: String
    let startedAt: String
    let minutes: Int
    let title: String
    let summary: String
    let points: [String]
    let tasks: [ListenTask]
    /// What was heard, only when one session was opened.
    var lines: [String]

    struct ListenTask: Decodable, Hashable, Identifiable {
        let n: Int
        let text: String
        let due: String
        let added: Bool
        var id: Int { n }
    }

    enum CodingKeys: String, CodingKey {
        case id, status, channel, minutes, title, summary, points, tasks, lines
        case startedAt = "started_at"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? ""
        channel = try c.decodeIfPresent(String.self, forKey: .channel) ?? ""
        startedAt = try c.decodeIfPresent(String.self, forKey: .startedAt) ?? ""
        minutes = try c.decodeIfPresent(Int.self, forKey: .minutes) ?? 0
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        points = try c.decodeIfPresent([String].self, forKey: .points) ?? []
        tasks = try c.decodeIfPresent([ListenTask].self, forKey: .tasks) ?? []
        lines = try c.decodeIfPresent([String].self, forKey: .lines) ?? []
    }

    var saved: Bool { status == "saved" }
    var tasksLeft: [ListenTask] { tasks.filter { !$0.added } }
}

struct ListenOutcome: Decodable {
    let ok: Bool
    let reply: String
}

private struct ListenSessions: Decodable { let sessions: [ListenSession] }
private struct ListenOne: Decodable { let session: ListenSession }
private struct ListenWhich: Encodable { let which: [Int] }

extension APIClient {
    func listenSessions() async throws -> [ListenSession] {
        let r: ListenSessions = try await fetch("/api/listen")
        return r.sessions
    }

    func listenSession(id: String) async throws -> ListenSession {
        let r: ListenOne = try await fetch("/api/listen/\(URLEscape.segment(id))")
        return r.session
    }

    func saveListen(id: String) async throws -> ListenOutcome {
        try await fetch("/api/listen/\(URLEscape.segment(id))/save", method: "POST")
    }

    func discardListen(id: String) async throws -> ListenOutcome {
        try await fetch("/api/listen/\(URLEscape.segment(id))/discard", method: "POST")
    }

    func addListenTasks(id: String, which: [Int]) async throws -> ListenOutcome {
        try await fetch("/api/listen/\(URLEscape.segment(id))/tasks", method: "POST", body: ListenWhich(which: which))
    }
}
