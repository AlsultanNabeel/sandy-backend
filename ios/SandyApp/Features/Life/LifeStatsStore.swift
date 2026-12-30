import SwiftUI

/// My Life's numbers from the server (the whole log), kept on disk, plus what was made
/// on the phone since they were counted.
@MainActor
final class LifeStatsStore: ObservableObject {
    static let shared = LifeStatsStore()
    @Published private var counted: LifeStats?
    private var countedAt = Date.distantPast
    /// Set on the phone and not counted by the server yet.
    @Published private var localBudget: Double?
    @Published private var localCurrency: String?
    /// The lists Sandy keeps from chat («project:<name>»), read with My Life's numbers.
    @Published private(set) var projects: [String] = []

    var stats: LifeStats {
        var out = (counted ?? LifeStats(spent: 0, byCategory: [:], budget: 0))
            .including(LogStore.madeSince(countedAt))
        if let localBudget { out.budget = localBudget }
        if let localCurrency { out.currency = localCurrency }
        return out
    }

    /// Signed out: the next account starts from nothing, not from these numbers.
    func reset() {
        counted = nil
        countedAt = .distantPast
        localBudget = nil
        localCurrency = nil
        projects = []
    }

    func setBudget(api: APIClient, _ amount: Double) {
        localBudget = amount
        Task { try? await api.setBudget(amount) }
    }

    func noteCurrency(_ code: String) { localCurrency = code }

    func setCurrency(api: APIClient, _ code: String) {
        noteCurrency(code)
        Task { try? await api.setCurrency(code) }
    }

    /// The first currency an expense is added in is his own from then on, on the server as here.
    func firstCurrency(_ code: String) {
        if stats.currency?.isEmpty == true { localCurrency = code }
    }

    /// Called after an expense is added on the phone: a notification when this month's
    /// spending crosses 80% or 100% of the limit.
    func checkBudget(adding amount: Double) {
        let now = stats
        guard let budget = now.budget, budget > 0 else { return }
        let before = now.spent - amount
        for (share, key) in [(1.0, "life.budget.over"), (0.8, "life.budget.near")]
        where before < budget * share && now.spent >= budget * share {
            NotificationManager.shared.notifyNow(
                title: LanguageManager.shared.s("life.budget.title"),
                body: String(format: LanguageManager.shared.s(key),
                             AppLocale.number(Int(now.spent.rounded())), AppLocale.number(Int(budget.rounded()))))
            return
        }
    }

    /// `withProjects`: My Life also shows the project lists. What comes back mid-pull goes
    /// on screen only once the pull is over (`LoadableStore.whenNotPulling`).
    func load(api: APIClient, withProjects: Bool = false) async {
        if counted == nil, let cached = DiskCache.load(LifeStats.self, key: "life.stats",
                                                       userId: api.currentUserId) {
            counted = cached
        }
        let session = AccountSession.generation
        async let listsCall = withProjects ? try? await api.projectLists() : nil
        let fresh = Outbox.shared.isEmpty ? try? await api.stats() : nil
        let lists = await listsCall
        guard session == AccountSession.generation else { return }
        LoadableStore.whenNotPulling { [self] in
            guard session == AccountSession.generation else { return }
            if let lists, lists != projects { projects = lists }
            guard let fresh else { return }
            countedAt = Date()
            counted = fresh
            localBudget = nil
            localCurrency = nil
            DiskCache.save(fresh, key: "life.stats", userId: api.currentUserId)
        }
    }
}
