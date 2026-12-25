import Foundation

/// Who sees the Services screen: an account the server turned `connections` on for.
enum ConnectionsAccess {
    static let flag = "connections"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// The services he connects (`APIClient+Connections`). A refusal is the server's own words.
@MainActor
final class ConnectionsStore: LoadableStore {
    @Published var services: [ConnectedService] = []
    /// The service being connected or disconnected: its row waits.
    @Published var busy: String?

    var known: [ConnectedService] { services.filter { !$0.own } }
    var own: [ConnectedService] { services.filter(\.own) }

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let rows = try await api.connections()
            guard isCurrentLoad(gen) else { return }
            services = rows
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("connections.loadFailed") }
        }
    }

    /// Starts one, sends him to its own sign-in page (`signIn`), and finishes with what it handed
    /// back. True once connected; closing the page is no failure and says nothing.
    func connect(_ service: String, api: APIClient, signIn: (URL) async throws -> URL) async -> Bool {
        guard busy == nil else { return false }
        busy = service
        defer { busy = nil }
        clearNotice()
        do {
            let start = try await api.startConnection(service)
            if start.service == nil {
                guard let page = start.url.flatMap(URL.init(string:)), page.scheme?.lowercased() == "https" else {
                    notify("connections.failed")
                    return false
                }
                // Closed by him, or the page could not open: nothing was connected.
                guard let back = try? await signIn(page) else { return false }
                guard let handed = ConnectionReturn(back) else {
                    notify("connections.refused")
                    return false
                }
                _ = try await api.finishConnection(handed)
            }
            services = try await api.connections()
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            if !error.isCancellation { notify("connections.failed") }
        }
        return false
    }

    func remove(_ service: ConnectedService, api: APIClient) async {
        guard busy == nil else { return }
        busy = service.key
        defer { busy = nil }
        clearNotice()
        do {
            try await api.removeConnection(key: service.key)
            services = try await api.connections()
        } catch {
            if !error.isCancellation { notify("connections.removeFailed") }
        }
    }
}
