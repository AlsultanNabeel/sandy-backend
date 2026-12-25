import Foundation

// The Services screen (`api/connections_api.py`, behind the `connections` switch): the outside
// services he connects to Sandy, each by his own sign-in.

/// One service: one Sandy knows (`own` false), connected or not, or one he added by its address.
struct ConnectedService: Decodable, Identifiable, Hashable {
    let key: String
    let name: String
    let status: String
    let own: Bool
    /// Where he picks what she may see there (GitHub's repositories), on the service's own page.
    var manage: String?

    static let on = "on", expired = "expired", off = "off", notReady = "not_ready"

    var id: String { key }
    var isConnected: Bool { status == Self.on || status == Self.expired }
    var manageURL: URL? { manage.flatMap(URL.init(string:)) }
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

private struct ConnectionsResponse: Decodable { let services: [ConnectedService] }
private struct ConnectionFinished: Decodable { let service: ConnectedService }
private struct ConnectionAsk: Encodable { let service: String }

extension APIClient {
    func connections() async throws -> [ConnectedService] {
        let r: ConnectionsResponse = try await fetch("/api/connections")
        return r.services
    }

    /// `service` is a known one's key, or any service's address.
    func startConnection(_ service: String) async throws -> ConnectionStart {
        try await fetch("/api/connections/start", method: "POST", body: ConnectionAsk(service: service))
    }

    func finishConnection(_ back: ConnectionReturn) async throws -> ConnectedService {
        let r: ConnectionFinished = try await fetch("/api/connections/finish", method: "POST", body: back)
        return r.service
    }

    func removeConnection(key: String) async throws {
        try await send("/api/connections/\(URLEscape.segment(key))", method: "DELETE")
    }
}
