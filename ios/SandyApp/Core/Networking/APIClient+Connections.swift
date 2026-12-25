import Foundation

// The Services screen (`api/connections_api.py`, behind the `connections` switch): the outside
// services he connects to Sandy, each by his own sign-in.

/// A service he connected: one of the list (`own` false), or one he added by its address.
struct ConnectedService: Decodable, Identifiable, Hashable {
    let key: String
    let name: String
    let status: String
    let own: Bool
    /// Where he picks what she may see there (GitHub's repositories), on the service's own page.
    var manage: String?
    /// The same page, right after connecting, when he has picked nothing there yet.
    var pick: String?

    static let on = "on", expired = "expired"

    var id: String { key }
    var manageURL: URL? { manage.flatMap(URL.init(string:)) }
    var pickURL: URL? { pick.flatMap(URL.init(string:)).flatMap { $0.scheme == "https" ? $0 : nil } }
}

/// A service of the list he picks from, and what she can do with it in one line.
struct ListedService: Decodable, Identifiable, Hashable {
    let key: String
    let name: String
    let line: String
    /// What else he may call it or what it is for, to find it by.
    let words: String
    let status: String

    var id: String { key }
    /// False for one the server is not set up for yet.
    var isReady: Bool { status != "not_ready" }
}

struct ServiceGroup: Decodable, Identifiable, Hashable {
    let key: String
    let name: String
    var services: [ListedService]

    var id: String { key }
}

/// The screen: his services, the ones she offered him on a call (their keys), and the list.
struct ConnectionsPage: Decodable {
    let services: [ConnectedService]
    let offered: [String]
    let groups: [ServiceGroup]
}

/// What starting one gives: the page he signs in on, or the service itself when it asks no sign-in.
struct ConnectionStart: Decodable {
    let url: String?
    let service: ConnectedService?
}

/// What a service hands back at the end of the sign-in, on its way to the server.
struct ConnectionReturn: Encodable, Equatable {
    let state: String
    let code: String
    let iss: String

    /// Read from `sandy://connections/back?…`; nil for any other address, and for a sign-in he
    /// refused there (it brings no code).
    init?(_ url: URL) {
        guard url.scheme?.lowercased() == "sandy", url.host?.lowercased() == "connections", url.path == "/back" else {
            return nil
        }
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let value = { (name: String) in query.first { $0.name == name }?.value ?? "" }
        guard !value("state").isEmpty, !value("code").isEmpty else { return nil }
        (state, code, iss) = (value("state"), value("code"), value("iss"))
    }
}

private struct ConnectionFinished: Decodable { let service: ConnectedService }
private struct ConnectionAsk: Encodable { let service: String }

extension APIClient {
    func connections() async throws -> ConnectionsPage {
        try await fetch("/api/connections")
    }

    /// `service` is the key of one of the list, or any service's address.
    func startConnection(_ service: String) async throws -> ConnectionStart {
        try await fetch("/api/connections/start", method: "POST", body: ConnectionAsk(service: service))
    }

    func finishConnection(_ back: ConnectionReturn) async throws -> ConnectedService {
        let r: ConnectionFinished = try await fetch("/api/connections/finish", method: "POST", body: back)
        return r.service
    }

    /// His no to one she offered on a call.
    func dismissConnection(key: String) async throws {
        try await send("/api/connections/dismiss", method: "POST", body: ConnectionAsk(service: key))
    }

    func removeConnection(key: String) async throws {
        try await send("/api/connections/\(URLEscape.segment(key))", method: "DELETE")
    }
}
