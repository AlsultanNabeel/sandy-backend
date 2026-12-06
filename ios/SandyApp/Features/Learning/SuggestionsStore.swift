import SwiftUI

/// Who sees the Suggestions screen: an account the server turned `routines` on for.
enum SuggestionsAccess {
    static let flag = "routines"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// What Sandy offers to do on her own (`APIClient+Learning`), and his answer from the screen:
/// a yes runs it once, as in the chat; a no counts; «never» drops it for good.
@MainActor
final class SuggestionsStore: LoadableStore {
    @Published var suggestions: [Suggestion] = []
    @Published var today = SuggestionsToday(offered: 0, max: 2)
    /// Sandy's own words about what his yes set up.
    @Published var done = ""

    var open: [Suggestion] { suggestions.filter(\.open) }
    var accepted: [Suggestion] { suggestions.filter(\.done) }
    var unwanted: [Suggestion] { suggestions.filter(\.unwanted) }

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let page = try await api.suggestions()
            guard isCurrentLoad(gen) else { return }
            suggestions = page.suggestions
            today = page.today
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("learning.loadFailed") }
        }
    }

    func accept(id: String, api: APIClient) async {
        clearNotice()
        done = ""
        do {
            let out = try await api.acceptSuggestion(id: id)
            done = out.reply ?? ""
            set("accepted", id: id)
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("learning.saveFailed")
        }
    }

    func refuse(id: String, never: Bool, api: APIClient) async {
        clearNotice()
        do {
            if let status = try await api.refuseSuggestion(id: id, never: never) { set(status, id: id) }
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("learning.saveFailed")
        }
    }

    private func set(_ status: String, id: String) {
        if let i = suggestions.firstIndex(where: { $0.id == id }) { suggestions[i].status = status }
    }
}
