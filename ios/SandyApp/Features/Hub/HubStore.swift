import SwiftUI

/// Who sees «بانتظارك» on Today: an account the server turned `hub` on for.
enum HubAccess {
    static let flag = "hub"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// The hub (`APIClient+Hub`): read, its count for the bell, and each item acted on: a held
/// question answered here (once, by its nonce), the rest through their own routes.
@MainActor
final class HubStore: LoadableStore {
    @Published var page = HubPage.empty

    /// Counts the items taken off: a read that left before one still has it, so it is not shown.
    private var dropped = 0

    var count: Int { page.count }
    var isEmpty: Bool { page.results.isEmpty && page.drafts.isEmpty && page.waiting.isEmpty }
    /// Everything in the order Today shows it: what waits for his answer, what came in, the drafts.
    var all: [HubItem] { page.waiting + page.results + page.drafts }

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        let at = dropped
        do {
            let read = try await api.hub()
            guard isCurrentLoad(gen), at == dropped else { return }
            page = read
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("hub.loadFailed") }
        }
    }

    /// The hub again, quietly (`HubFollow`): no spinner, no notice; a failed try waits for the next.
    func refresh(api: APIClient) async {
        let at = dropped
        guard !loading, let read = try? await api.hub(), at == dropped else { return }
        page = read
    }

    /// The action asks once more first: a yes that takes something away or sends it out, and a
    /// draft's delete, as any delete in the app.
    static func asksFirst(_ item: HubItem, action: String) -> Bool {
        (action == "yes" && item.destructive) || action == "delete"
    }

    /// «باقي ٧ دقايق» for a held question, from its `expires_at`; nil when it has none or is over.
    static func timeLeft(_ item: HubItem, now: Date = Date(), lang: LanguageManager) -> String? {
        guard let end = item.expires, end > now else { return nil }
        let minutes = Int((end.timeIntervalSince(now) / 60).rounded(.up))
        return lang.n("hub.timeLeft", minutes)
    }

    /// Does `action` (not «open», which the screen does) and takes the item off; Sandy's reply to
    /// an answer comes back to be shown. A question gone meanwhile says so and goes too.
    @discardableResult
    func act(_ item: HubItem, action: String, api: APIClient) async -> String? {
        clearNotice()
        do {
            let reply = try await perform(item, action: action, api: api)
            drop(item)
            NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil)
            return reply
        } catch let error as APIError {
            if error.code == "question_gone" { drop(item) }
            notice = error.message
        } catch {
            notify("hub.actFailed")
        }
        return nil
    }

    /// Opening a result is seeing it: the server is told at once, and the item leaves Today when
    /// its card closes (`drop`). A failed try is quiet: the next read brings it back.
    func seen(_ item: HubItem, api: APIClient) async {
        guard item.actions.contains("seen") else { return }
        _ = try? await perform(item, action: "seen", api: api)
    }

    private func perform(_ item: HubItem, action: String, api: APIClient) async throws -> String? {
        switch (item.kind, action) {
        case ("question", "yes"), ("question", "no"):
            guard let thread = item.thread, let nonce = item.nonce else { return nil }
            return try await api.answerHub(thread: thread, nonce: nonce, said: action).reply
        case ("job", "seen"):
            try await api.markBackgroundJobSeen(id: item.id)
        case ("result", "seen"):
            if let task = item.task { try await api.markScheduledTaskSeen(id: task, results: [item.id]) }
        case ("robot_news", "seen"):
            try await api.markRobotNewsSeen(version: item.id)
        case ("skill", "activate"):
            try await api.activateSkill(id: item.id)
        case ("skill", "delete"):
            try await api.removeSkill(id: item.id)
        case ("suggestion", "accept"):
            _ = try await api.acceptSuggestion(id: item.id)
        case ("suggestion", "refuse"):
            _ = try await api.refuseSuggestion(id: item.id, never: false)
        case ("connect", "refuse"):
            try await api.dismissConnection(key: item.id)
        default:
            break
        }
        return nil
    }

    func drop(_ item: HubItem) {
        dropped += 1
        let before = page.results.count + page.drafts.count + page.waiting.count
        page.results.removeAll { $0.id == item.id && $0.kind == item.kind }
        page.drafts.removeAll { $0.id == item.id && $0.kind == item.kind }
        page.waiting.removeAll { $0.id == item.id && $0.kind == item.kind }
        let gone = before - (page.results.count + page.drafts.count + page.waiting.count)
        page.count = Swift.max(0, page.count - gone)
    }
}

extension Notification.Name {
    /// Something in the hub changed away from its screen (the server's `{"sync": "hub"}`).
    static let sandyHubChanged = Notification.Name("sandyHubChanged")
}
