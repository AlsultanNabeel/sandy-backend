import Combine
import Foundation

enum DeepLink: Equatable {
    case call, chat, home, quickAdd, reminders, tasksList, scheduledTasks, suggestions, hub, connections
    /// A page to sign in to by hand (`sandy://browser/login?url=…`); `outside` when another app
    /// or a web page opened it: only for a site already on his list.
    case browserLogin(URL, outside: Bool)
    /// «Sandy's browser» for a fill (`sandy://browser/live?job=…`).
    case browserLive(String)
    /// The Sites screen on one site, from a refusal for its level (`sandy://browser/site?site=…`).
    case browserSite(String)
    /// One of his pages (`sandy://boards/<id>`), from «open the page» under a reply.
    case board(String)
}

/// Routes sandy://call, call/end, chat, home (the tab of his devices), quickadd, reminders and todo (his tasks; from the widgets), focus/stop, tasks (a task's email:
/// «افتح المهمة» opens the Tasks screen), suggestions (the Suggestions screen), hub («بانتظارك» on Today), connections (the Services screen),
/// browser/login?url=, browser/live?job= and
/// browser/site?site= (links in Sandy's replies) and boards/<id> (a page she made).
/// A link arriving before the main screen exists waits in `pending` for `MainTabView`, a
/// minute at most and never across a sign-out: a «talk to Sandy» tapped signed out must not
/// open the mic minutes later, once sign-in is done.
@MainActor
final class DeepLinkRouter: ObservableObject {
    static let shared = DeepLinkRouter()

    @Published private(set) var pending: DeepLink?
    private var pendingAt = Date.distantPast
    static let pendingLife: TimeInterval = 60

    func ask(_ link: DeepLink) {
        pendingAt = Date()
        pending = link
    }

    /// The waiting link, once; nil when there is none or it waited too long.
    func take(now: Date = Date()) -> DeepLink? {
        defer { pending = nil }
        guard let link = pending, now.timeIntervalSince(pendingAt) < Self.pendingLife else { return nil }
        return link
    }

    /// Signed out: a waiting link goes with the session.
    func drop() {
        pending = nil
    }

    let endCall = PassthroughSubject<Void, Never>()

    /// Returns false for URLs that are not ours (e.g. Google sign-in). `outside` is false only
    /// for a link tapped in the app itself (her reply).
    @discardableResult
    func handle(_ url: URL, outside: Bool = true) -> Bool {
        guard url.scheme?.lowercased() == "sandy" else { return false }
        let host = (url.host ?? "").lowercased()
        let path = url.path.lowercased()
        switch host {
        case "call":
            if path == "/end" {
                endCall.send()
                CallLiveActivity.shared.end()
            } else if !CallLiveActivity.shared.isCallRunning {
                ask(.call)
            }
        case "browser":
            if let link = Self.browserLink(url, path: path, outside: outside) { ask(link) }
        case "boards":
            if let id = Self.boardID(url) { ask(.board(id)) }
        case "focus":
            if path == "/stop" { FocusLiveActivity.shared.stopFromLink() }
        default:
            if let link = Self.screens[host] { ask(link) }
        }
        return true
    }

    /// The links that only open a screen, by their host.
    private static let screens: [String: DeepLink] = [
        "chat": .chat, "home": .home, "quickadd": .quickAdd, "reminders": .reminders, "todo": .tasksList,
        "tasks": .scheduledTasks, "suggestions": .suggestions, "hub": .hub,
        "connections": .connections,
    ]

    /// A `sandy://browser/...` link: a sign-in page (https only), a fill to watch, or a site.
    private static func browserLink(_ url: URL, path: String, outside: Bool) -> DeepLink? {
        let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let value = { (name: String) in query.first { $0.name == name }?.value }
        if path == "/login", let raw = value("url"), let page = URL(string: raw),
           page.scheme?.lowercased() == "https", page.host != nil {
            return .browserLogin(page, outside: outside)
        } else if path == "/live", let job = value("job"), !job.isEmpty {
            return .browserLive(job)
        } else if path == "/site", let site = value("site").map(BrowserSite.name(of:)), !site.isEmpty {
            return .browserSite(site)
        }
        return nil
    }

    /// A page's id from `sandy://boards/<id>`: letters and digits only, at most 64.
    private static func boardID(_ url: URL) -> String? {
        let id = String(url.path.dropFirst())
        guard !id.isEmpty, id.count <= 64, id.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber) }) else {
            return nil
        }
        return id
    }

    /// Link left by the Control Center intent; ignored if stale so it can't start a call days later.
    func consumeSharedPending() {
        let store = UserDefaults(suiteName: SandyLinks.appGroup)
        guard let raw = store?.string(forKey: SandyLinks.pendingKey) else { return }
        let at = store?.double(forKey: SandyLinks.pendingAtKey) ?? 0
        store?.removeObject(forKey: SandyLinks.pendingKey)
        store?.removeObject(forKey: SandyLinks.pendingAtKey)
        guard Date().timeIntervalSince1970 - at < 60, let url = URL(string: raw) else { return }
        handle(url)
    }
}
