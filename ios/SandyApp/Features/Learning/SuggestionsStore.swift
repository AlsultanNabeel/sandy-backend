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
    /// His weekly summary, by email and push, on the day and at the time he picks here.
    @Published var weekly = WeeklySummary.off
    /// What the server has, and the change on its way to it (0: none).
    private var savedWeekly = WeeklySummary.off
    private var weeklyTurn = 0
    private var weeklySend: Task<Void, Never>?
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
            savedWeekly = page.weekly ?? .off
            if weeklyTurn == 0 { weekly = savedWeekly }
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

    /// What the server kept; a refusal keeps what he had and says its words.
    /// Shown at once and sent once he stops for a moment (a wheel changes at every step), one at
    /// a time, so the last one is what stays; one that did not save goes back.
    func setWeekly(_ wanted: WeeklySummary, api: APIClient, after pause: Duration = .milliseconds(600)) async {
        clearNotice()
        weekly = wanted
        weeklyTurn += 1
        let mine = weeklyTurn
        try? await Task.sleep(for: pause)
        guard mine == weeklyTurn else { return }
        let before = weeklySend
        let send = Task {
            await before?.value
            guard mine == weeklyTurn else { return }
            do {
                savedWeekly = try await api.setWeeklySummary(wanted)
            } catch let error as APIError {
                if mine == weeklyTurn { notice = error.message }
            } catch {
                if mine == weeklyTurn { notify("learning.saveFailed") }
            }
            guard mine == weeklyTurn else { return }
            weekly = savedWeekly
            weeklyTurn = 0
        }
        weeklySend = send
        await send.value
    }

    private func set(_ status: String, id: String) {
        if let i = suggestions.firstIndex(where: { $0.id == id }) { suggestions[i].status = status }
    }
}
