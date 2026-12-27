import Foundation

// His background work (`api/jobs_api.py`, behind the `jobs` switch): a job Sandy works on after
// her reply, followed under the reply that started it and marked seen from the hub.

struct BackgroundJob: Decodable, Identifiable, Hashable {
    let id: String
    let title: String
    let status: String
    let steps: Int
    let line: String
    /// Its end was told (in the chat, on a call, or to his phone).
    var told = false

    static let running = "running", done = "done", failed = "failed", stopped = "stopped"

    var isRunning: Bool { status == Self.running }
    /// Over, and what Sandy said about it is in the chat.
    var settled: Bool { !isRunning && told }

    enum CodingKeys: String, CodingKey { case id, title, status, steps, line, told }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        status = try c.decode(String.self, forKey: .status)
        steps = try c.decodeIfPresent(Int.self, forKey: .steps) ?? 0
        line = try c.decodeIfPresent(String.self, forKey: .line) ?? ""
        told = try c.decodeIfPresent(Bool.self, forKey: .told) ?? false
    }
}

private struct BackgroundJobResponse: Decodable { let job: BackgroundJob }

extension APIClient {
    func backgroundJob(id: String) async throws -> BackgroundJob {
        let r: BackgroundJobResponse = try await fetch("/api/jobs/\(URLEscape.segment(id))")
        return r.job
    }

    /// Stops it where it is; the job as it is after.
    func stopBackgroundJob(id: String) async throws -> BackgroundJob {
        let r: BackgroundJobResponse = try await fetch("/api/jobs/\(URLEscape.segment(id))/stop", method: "POST")
        return r.job
    }

    func markBackgroundJobSeen(id: String) async throws {
        try await send("/api/jobs/\(URLEscape.segment(id))/seen", method: "POST")
    }
}
