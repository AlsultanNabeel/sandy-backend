import Foundation

// The browser (`api/browser_api.py`, behind the `browser` switch): the sites Sandy may open,
// his level and sign-in on each, «Sandy's browser» for a fill, and the emergency stop.

/// One site: what Sandy may do there («read», «fill», «submit») and whether his sign-in is kept.
struct BrowserSite: Decodable, Identifiable, Hashable {
    let site: String
    var level: String
    var signedIn: Bool
    let sessionAt: String?
    /// The other addresses he let the site talk to (its own backend), each forgotten here.
    var trusted: [String]
    /// The other addresses he told her no to for this site: never asked about again until forgotten here.
    var refused: [String]

    var id: String { site }

    static let read = "read", fill = "fill", submit = "submit"
    static let levels = [read, fill, submit]

    /// The site a name or a link he types belongs to: its host, lowercase, without «www.»
    /// (the server reads it the same way, `browser_sites.site_of`).
    static func name(of typed: String) -> String {
        let raw = typed.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let host = URLComponents(string: raw.contains("://") ? raw : "https://" + raw)?.host ?? raw
        return host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
    }

    enum CodingKeys: String, CodingKey {
        case site, level, trusted, refused
        case signedIn = "signed_in", sessionAt = "session_at"
    }

    /// A server from before trusted or refused hosts sends none: the list is empty, the site still reads.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        site = try c.decode(String.self, forKey: .site)
        level = try c.decode(String.self, forKey: .level)
        signedIn = try c.decode(Bool.self, forKey: .signedIn)
        sessionAt = try c.decodeIfPresent(String.self, forKey: .sessionAt)
        trusted = try c.decodeIfPresent([String].self, forKey: .trusted) ?? []
        refused = try c.decodeIfPresent([String].self, forKey: .refused) ?? []
    }
}

/// A fill still open: running, waiting for his yes, or his to finish.
struct BrowserJob: Decodable, Identifiable, Hashable {
    let id: String
    let site: String
    let status: String
    /// The conversation it was asked from.
    var thread: String?
}

/// A fill as the live view shows it: open or not, the conversation it was asked from, and the
/// question it waits on, word for word as the chat asked it.
struct BrowserJobView: Decodable, Equatable {
    struct Ask: Decodable, Equatable {
        /// «confirm»: its question to send (yes or no). «needs»: the fields it needs.
        let kind: String
        let text: String
    }
    /// One step it took: what it did and on which page, never what it typed.
    struct Step: Decodable, Equatable, Hashable {
        let at: String
        let did: String
        let page: String
    }
    let id: String
    let open: Bool
    let thread: String
    let ask: Ask?
    /// «done» once it finished; the others are why it stopped (a server from before sends none).
    var status: String?
    /// Once it ended: why, in Sandy's words (a server from before sends none).
    var ended: String?
    /// Its last steps, oldest first.
    var steps: [Step]?
    /// Whether it kept a last look at the page (`browserShot`).
    var shot: Bool?
}

/// Steel's view of a fill: to watch, or (`control`) to drive.
struct BrowserLive: Decodable, Equatable {
    let url: String
    let control: Bool
}

/// What the phone hands the server after he signs in by hand: that site's cookies and its
/// storage, never a password.
struct BrowserSignIn: Encodable {
    struct Cookie: Encodable {
        let name: String
        let value: String
        let domain: String
        let path: String
        let secure: Bool
        let httpOnly: Bool
        let expires: Double?
        let sameSite: String?
    }
    let cookies: [Cookie]
    let storage: [String: [String: String]]
}

private struct BrowserSitesResponse: Decodable { let sites: [BrowserSite] }
private struct BrowserSiteResponse: Decodable { let site: BrowserSite }
private struct BrowserJobsResponse: Decodable { let jobs: [BrowserJob] }
private struct BrowserLevelBody: Encodable { let level: String }
private struct StopState: Decodable { let stopped: Bool }

extension APIClient {
    func browserSites() async throws -> [BrowserSite] {
        let r: BrowserSitesResponse = try await fetch("/api/browser/sites")
        return r.sites
    }

    func setBrowserLevel(site: String, level: String) async throws -> BrowserSite {
        let r: BrowserSiteResponse = try await fetch("/api/browser/sites/\(URLEscape.segment(site))",
                                                     method: "PATCH", body: BrowserLevelBody(level: level))
        return r.site
    }

    func saveBrowserSignIn(site: String, signIn: BrowserSignIn) async throws -> BrowserSite {
        let r: BrowserSiteResponse = try await fetch("/api/browser/sites/\(URLEscape.segment(site))/session",
                                                     method: "POST", body: signIn)
        return r.site
    }

    /// «طلّعها»: his sign-in forgotten; the level stays.
    func signOutBrowserSite(site: String) async throws -> BrowserSite {
        let r: BrowserSiteResponse = try await fetch("/api/browser/sites/\(URLEscape.segment(site))/session",
                                                     method: "DELETE")
        return r.site
    }

    /// His yes or no about an address the site talks to, forgotten: she asks again next time.
    func forgetBrowserHost(site: String, host: String) async throws -> BrowserSite {
        let r: BrowserSiteResponse = try await fetch(
            "/api/browser/sites/\(URLEscape.segment(site))/hosts/\(URLEscape.segment(host))", method: "DELETE")
        return r.site
    }

    func browserJobs() async throws -> [BrowserJob] {
        let r: BrowserJobsResponse = try await fetch("/api/browser/jobs")
        return r.jobs
    }

    /// His words said in a conversation away from its screen (the live view's answer to a fill's
    /// question), as the chat says them: his line kept, the turn run on `/api/agent` under one
    /// id (kept by the caller for another try), her reply kept with the fill it names; nil when
    /// no reply came.
    func say(_ text: String, in thread: String, id: String) async -> ChatReply? {
        try? await appendMessage(cid: thread, role: "user", text: text, clientMsgId: id)
        guard let said = try? await sendMessageStreaming(text, conversationId: thread, clientMsgId: id,
                                                         onChunk: { _ in }) else { return nil }
        try? await appendMessage(cid: thread, role: "sandy", text: said.reply, liveJob: said.liveJob)
        return said
    }

    func browserJob(job: String) async throws -> BrowserJobView {
        try await fetch("/api/browser/jobs/\(URLEscape.segment(job))")
    }

    /// An ended fill's last look at the page, a JPEG; never of a password or card page.
    func browserShot(job: String) async throws -> Data {
        try await rawGet("/api/browser/jobs/\(URLEscape.segment(job))/shot", timeout: 30)
    }

    func browserLive(job: String) async throws -> BrowserLive {
        try await fetch("/api/browser/jobs/\(URLEscape.segment(job))/live")
    }

    /// «خليني أكمّل أنا»: Sandy stops and the view is his to drive.
    func takeOverBrowserJob(job: String) async throws -> BrowserLive {
        try await fetch("/api/browser/jobs/\(URLEscape.segment(job))/takeover", method: "POST")
    }

    /// «رجّع التحكم لساندي»: the page he took over is hers again, and she goes on from where it is.
    func giveBackBrowserJob(job: String) async throws {
        try await send("/api/browser/jobs/\(URLEscape.segment(job))/giveback", method: "POST")
    }

    func stopState() async throws -> Bool {
        let r: StopState = try await fetch("/api/stop")
        return r.stopped
    }

    /// The emergency stop (true) or everything back on (false); the state the server keeps.
    func setStopped(_ stopped: Bool) async throws -> Bool {
        let r: StopState = try await fetch("/api/stop", method: stopped ? "POST" : "DELETE")
        return r.stopped
    }
}
