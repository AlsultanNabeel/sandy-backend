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
    @Published var groups: [ServiceGroup] = []
    /// The keys of the ones she offered on a call.
    @Published var offered: [String] = []
    /// The service being connected or disconnected: its row waits.
    @Published var busy: String?
    /// Where he goes on to right after connecting one that shows her nothing until he picks.
    private(set) var next: URL?

    var offers: [ListedService] { groups.flatMap(\.services).filter { offered.contains($0.key) } }

    /// The list without what he has connected, or what a search leaves of it: every word he typed
    /// is in the service's name, its line or its words. A group with nothing left goes.
    func list(matching search: String = "") -> [ServiceGroup] {
        let mine = Set(services.map(\.key))
        let typed = Self.folded(search).split(separator: " ")
        return groups.compactMap { group in
            var left = group
            left.services = group.services.filter { service in
                let words = Self.folded([service.name, service.line, service.words, group.name].joined(separator: " "))
                return !mine.contains(service.key) && typed.allSatisfy { words.contains($0) }
            }
            return left.services.isEmpty ? nil : left
        }
    }

    private static func folded(_ text: String) -> String {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            .replacingOccurrences(of: "[أإآ]", with: "ا", options: .regularExpression)
    }

    private func show(_ page: ConnectionsPage) {
        (services, groups, offered) = (page.services, page.groups, page.offered)
    }

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let page = try await api.connections()
            guard isCurrentLoad(gen) else { return }
            show(page)
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("connections.loadFailed") }
        }
    }

    /// Starts one, sends him to its own sign-in page (`signIn`), and finishes with what it handed
    /// back. True once connected; closing the page is no failure and says nothing.
    func connect(_ service: String, api: APIClient, signIn: (URL) async throws -> URL) async -> Bool {
        guard busy == nil else { return false }
        busy = service
        next = nil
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
                next = try await api.finishConnection(handed).pickURL
            }
            // Connected already: a list that does not come is the next read's.
            if let page = try? await api.connections() { show(page) }
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            if !error.isCancellation { notify("connections.failed") }
        }
        return false
    }

    /// His no to one she offered: it stays in the list, and she does not offer it again.
    func dismiss(_ service: ListedService, api: APIClient) async {
        do {
            try await api.dismissConnection(key: service.key)
            offered.removeAll { $0 == service.key }
        } catch {
            if !error.isCancellation { notify("connections.failed") }
        }
    }

    func remove(_ service: ConnectedService, api: APIClient) async {
        guard busy == nil else { return }
        busy = service.key
        defer { busy = nil }
        clearNotice()
        do {
            try await api.removeConnection(key: service.key)
            show(try await api.connections())
        } catch {
            if !error.isCancellation { notify("connections.removeFailed") }
        }
    }
}
