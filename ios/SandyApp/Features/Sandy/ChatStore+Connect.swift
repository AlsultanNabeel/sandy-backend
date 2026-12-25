import Foundation

/// The button of a service she offered under a reply (`ChatPart.connect`).
extension ChatStore {
    /// His own sign-in on the service's page, then his line so she goes on with what he asked.
    /// Closing the page leaves the button; a conversation he left meanwhile is not written in.
    func connect(api: APIClient, _ part: ChatPart, on id: UUID, through services: ConnectionsStore,
                 signIn: (URL) async throws -> URL) async -> String? {
        guard case .connect(_, let service, let text) = part, !replying, !stopping else { return nil }
        guard await services.connect(service, api: api, signIn: signIn) else {
            if !services.notice.isEmpty { NoticeCenter.shared.post(services.notice) }
            return nil
        }
        guard !replying, !stopping, let at = messages.firstIndex(where: { $0.id == id }) else { return nil }
        messages[at].parts.removeAll { !$0.isUndo && $0.isAction }
        return await send(api: api, text: text)
    }
}
