import SwiftUI

/// What a tool's name means on screen while it runs.
@MainActor
enum ChatStep {
    /// Her live line when the server sent one, else what the tool's name means.
    static func text(_ tool: String, line: String?) -> String {
        if let line, !line.trimmingCharacters(in: .whitespaces).isEmpty { return line }
        return label(tool)
    }

    static func label(_ tool: String) -> String {
        let lang = LanguageManager.shared
        let key = "chat.step." + tool
        let text = lang.s(key)
        return text == key ? lang.s("chat.step.other") : text
    }

    /// A reply deleted or changed something: the «… · تراجع» bar for a few seconds, which
    /// puts it back on the server; the tabs reload either way it ends.
    @MainActor
    static func offerUndo(_ made: ChatUndo, api: APIClient) {
        let lang = LanguageManager.shared
        UndoCenter.shared.offer(String(format: lang.s("chat.undo.offer"), made.label),
                                icon: "arrow.uturn.backward") {
            Task { @MainActor in await takeBack(turn: made.turn, api: api) }
        }
    }

    /// Takes back what a reply did (`POST /api/undo`), says how it went, and the tabs reload
    /// either way. `done` when it was taken back, with the server's `said` when it sent one.
    @MainActor @discardableResult
    static func takeBack(turn: String, api: APIClient) async -> (done: Bool, said: String?) {
        let lang = LanguageManager.shared
        defer { NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil) }
        do {
            let said = try await api.undoReply(turn: turn)
            NoticeCenter.shared.post(said ?? lang.s("chat.undo.done"))
            return (true, said)
        } catch {
            NoticeCenter.shared.post(lang.s("chat.undo.failed"))
            return (false, nil)
        }
    }
}
