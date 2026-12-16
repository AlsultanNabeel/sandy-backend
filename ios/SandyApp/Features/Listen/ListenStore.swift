import SwiftUI

/// Who sees «جلسات الاستماع»: an account the server turned `listen` on for (`SANDY_FLAGS`).
enum ListenAccess {
    static let flag = "listen"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// His listening sessions (`APIClient+Listen`). Every change is the server's first and the list
/// reads again after it, so the page never shows what was not done; her reply is the notice.
@MainActor
final class ListenStore: LoadableStore {
    @Published var sessions: [ListenSession] = []
    @Published var working = false

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        do {
            let rows = try await api.listenSessions()
            guard isCurrentLoad(gen) else { return }
            sessions = rows
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("listen.loadFailed") }
        }
    }

    /// Runs one of her three actions, shows her words, and reads the list again.
    func act(api: APIClient, _ call: () async throws -> ListenOutcome) async -> Bool {
        working = true
        defer { working = false }
        clearNotice()
        do {
            let out = try await call()
            notice = out.reply
            await load(api: api)
            if !out.reply.isEmpty { notice = out.reply }
            return out.ok
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("listen.actionFailed")
        }
        return false
    }
}
