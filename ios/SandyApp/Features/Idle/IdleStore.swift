import SwiftUI

/// Who sees «حركات ساندي»: an account the server turned `idle_life` on for (`SANDY_FLAGS`).
enum IdleAccess {
    static let flag = "idle_life"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// Her moves between tasks (`APIClient+Idle`). Every change is the server's first; the page then
/// shows what the server says, so it never shows what was not done.
@MainActor
final class IdleStore: LoadableStore {
    @Published var settings: IdleSettings?
    @Published var working = false

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        do {
            let got = try await api.idleSettings()
            guard isCurrentLoad(gen) else { return }
            settings = got
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("idle.loadFailed") }
        }
    }

    /// A setting change: the page is the server's answer.
    func change(api: APIClient, _ call: () async throws -> IdleSettings) async {
        working = true
        defer { working = false }
        clearNotice()
        do {
            settings = try await call()
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("idle.actionFailed")
        }
    }

    /// A move now, his birthday, his way home: her words are the notice, then the page reads again.
    func act(api: APIClient, failed: String = "idle.actionFailed",
             _ call: () async throws -> IdleOutcome) async {
        working = true
        defer { working = false }
        clearNotice()
        do {
            let out = try await call()
            await load(api: api)
            if let reply = out.reply, !reply.isEmpty { notice = reply }
        } catch let error as APIError {
            notice = IdleText.refusal(error.code) ?? error.message
        } catch {
            notify(failed)
        }
    }
}

/// The page's words that hang on the server's values.
@MainActor
enum IdleText {
    static func refusal(_ code: String?) -> String? {
        switch code {
        case "locked": return L10nIdle.s("locked")
        case "no_robot": return L10nIdle.s("noRobot")
        case "unknown": return L10nIdle.s("unknownMove")
        case "empty": return L10nIdle.s("emptyMoment")
        default: return nil
        }
    }

    static func pace(_ pace: String, _ lang: LanguageManager) -> String {
        lang.s("idle.pace.\(pace)")
    }

    static func moment(_ name: String, _ lang: LanguageManager) -> String {
        lang.s("idle.moment.\(name)")
    }

    static func month(_ m: Int, _ lang: LanguageManager) -> String {
        lang.s("idle.month\(m)")
    }

    static func locked(_ move: IdleSettings.Move, days: Int, _ lang: LanguageManager) -> String {
        String(format: lang.s("idle.lockedIn"), AppLocale.number(max(move.day - days, 1)))
    }
}
