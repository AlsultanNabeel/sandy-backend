import Foundation

// This month's allowance (`api/allowance_api.py`): his own page, and the owner's list of
// everyone's (404 to anyone else).

/// What he used of this month's allowance, in shares: the server sends him no money.
struct Usage: Decodable, Equatable {
    struct Part: Decodable, Hashable {
        /// «chat», «voice», «search», «images», «browser», «background».
        let kind: String
        /// Its part of what he used, 0…1.
        let share: Double
    }

    /// «ok», «near», «over», «unlimited».
    let state: String
    /// How much of it is gone, 0…1; nil with no limit.
    let share: Double?
    /// The day it starts again, «2027-01-01».
    let renewsOn: String
    let by: [Part]

    enum CodingKeys: String, CodingKey {
        case state, share, renewsOn = "renews_on", by
    }

    /// That day on his own calendar: a date, not a moment, so no time zone moves it.
    var renewsDate: Date? {
        let n = renewsOn.split(separator: "-").compactMap { Int($0) }
        guard n.count == 3 else { return nil }
        return Calendar(identifier: .gregorian).date(from: DateComponents(year: n[0], month: n[1], day: n[2]))
    }
}

/// Everyone with a cost this month, in dollars, for the owner.
struct Allowances: Decodable, Equatable {
    struct User: Decodable, Identifiable, Hashable {
        let userId: String
        let label: String
        let usedUsd: Double
        /// 0 for no limit.
        let limitUsd: Double
        /// The limit is his own, not the default.
        let ownLimit: Bool
        let state: String

        var id: String { userId }

        enum CodingKeys: String, CodingKey {
            case userId = "user_id", label, state
            case usedUsd = "used_usd", limitUsd = "limit_usd", ownLimit = "own_limit"
        }
    }

    let defaultUsd: Double
    let users: [User]

    enum CodingKeys: String, CodingKey { case defaultUsd = "default_usd", users }
}

/// The line under a reply when the allowance is near its end, or used (`result["allowance"]`).
enum AllowanceNotice {
    static func line(_ value: Any?) -> String? {
        guard let text = (value as? [String: Any])?["text"] as? String, !text.isEmpty else { return nil }
        return text
    }
}

/// «usd» goes out even when it is nil, as null: the default again.
private struct LimitChange: Encodable {
    let user: String
    let usd: Double?

    enum CodingKeys: String, CodingKey { case user, usd }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(user, forKey: .user)
        try c.encode(usd, forKey: .usd)
    }
}

extension APIClient {
    func usage() async throws -> Usage {
        try await fetch("/api/usage")
    }

    func ownerAllowances() async throws -> Allowances {
        try await fetch("/api/owner/allowances")
    }

    /// One user's own limit: 0 for none, nil for the default again.
    func setAllowance(user: String, usd: Double?) async throws -> Allowances {
        try await fetch("/api/owner/allowances", method: "POST",
                        body: LimitChange(user: user, usd: usd))
    }
}
