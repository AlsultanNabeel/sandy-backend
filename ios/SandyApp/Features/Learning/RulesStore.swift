import SwiftUI

/// Who sees the Rules screen: an account the server turned `rules` on for (`SANDY_FLAGS`).
enum RulesAccess {
    static let flag = "rules"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// His rules (`APIClient+Learning`): read, added, changed, paused and removed. A refusal is
/// the server's own words, in his language.
@MainActor
final class RulesStore: LoadableStore {
    @Published var rules: [LearnedRule] = []
    @Published var max = 20

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let page = try await api.learnedRules()
            guard isCurrentLoad(gen) else { return }
            rules = page.rules
            max = page.max
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("learning.loadFailed") }
        }
    }

    /// Kept on the server first; true when it was.
    func add(_ text: String, api: APIClient) async -> Bool {
        clearNotice()
        do {
            let rule = try await api.addRule(text.trimmingCharacters(in: .whitespacesAndNewlines))
            rules.removeAll { $0.id == rule.id }
            rules.insert(rule, at: 0)
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("learning.saveFailed")
        }
        return false
    }

    /// New words; true when the server kept them.
    func edit(_ text: String, id: String, api: APIClient) async -> Bool {
        await change(RuleChange(text: text.trimmingCharacters(in: .whitespacesAndNewlines)), id: id, api: api)
    }

    /// Shown at once; put back when the server did not take it.
    func setPaused(_ paused: Bool, id: String, api: APIClient) async {
        guard let i = rules.firstIndex(where: { $0.id == id }) else { return }
        let before = rules[i].status
        rules[i].status = paused ? "paused" : "active"
        if !(await change(RuleChange(status: rules[i].status), id: id, api: api)),
           let j = rules.firstIndex(where: { $0.id == id }) {
            rules[j].status = before
        }
    }

    func remove(id: String, api: APIClient) async {
        clearNotice()
        do {
            try await api.removeRule(id: id)
            rules.removeAll { $0.id == id }
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("learning.saveFailed")
        }
    }

    private func change(_ change: RuleChange, id: String, api: APIClient) async -> Bool {
        clearNotice()
        do {
            let saved = try await api.changeRule(id: id, change: change)
            if let i = rules.firstIndex(where: { $0.id == id }) { rules[i] = saved }
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("learning.saveFailed")
        }
        return false
    }
}
