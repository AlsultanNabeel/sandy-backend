import SwiftUI

/// What he used of this month's allowance (`APIClient+Usage`).
@MainActor
final class UsageStore: LoadableStore {
    @Published var usage: Usage?

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let got = try await api.usage()
            guard isCurrentLoad(gen) else { return }
            usage = got
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("usage.loadFailed") }
        }
    }
}

/// Everyone's month and limit, for the owner; a change shows what the server then says.
@MainActor
final class AllowancesStore: LoadableStore {
    @Published var allowances: Allowances?
    @Published var saving = false

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let got = try await api.ownerAllowances()
            guard isCurrentLoad(gen) else { return }
            allowances = got
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("usage.loadFailed") }
        }
    }

    func setLimit(_ usd: Double?, for user: String, api: APIClient) async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        clearNotice()
        do {
            allowances = try await api.setAllowance(user: user, usd: usd)
            Haptics.play(.success)
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("usage.saveFailed")
        }
    }
}

enum UsageFormat {
    /// «٧٣٪», «73%». Anything used at all is at least one.
    static func percent(_ share: Double) -> String {
        let shown = share > 0 ? max(share, 0.01) : 0
        return shown.formatted(.percent.precision(.fractionLength(0)).locale(AppLocale.current))
    }

    static func day(_ date: Date) -> String {
        date.formatted(.dateTime.day().month(.wide).locale(AppLocale.current))
    }

    static func color(_ state: String) -> Color {
        state == "near" || state == "over" ? Theme.Colors.warn : Theme.Colors.accent
    }

    static func icon(_ kind: String) -> String {
        switch kind {
        case "chat": return "bubble.left"
        case "voice": return "phone"
        case "search": return "magnifyingglass"
        case "images": return "photo"
        case "browser": return "globe"
        default: return "gearshape"
        }
    }
}
