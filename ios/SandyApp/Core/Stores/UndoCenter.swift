import SwiftUI

/// The one «… · تراجع» offer on screen, for anything just ticked done or deleted.
///
/// A delete leaves the screen at once but reaches the server only when its offer ends
/// (four seconds, the next offer, or the app leaving the front), so «تراجع» puts it
/// back with nothing to recreate.
@MainActor
final class UndoCenter: ObservableObject {
    static let shared = UndoCenter()

    struct Offer: Identifiable {
        let id = UUID()
        let message: String
        let icon: String
        /// The row a delete took off the screen, kept out of reloads until it is sent.
        let hiding: String?
        let undo: () -> Void
        /// What happens if nobody undoes it (the server delete); nothing for a done tick.
        let commit: @MainActor () async -> Void
    }

    @Published private(set) var offer: Offer?
    /// Rows deleted on the phone whose delete has not reached the outbox yet: a reload
    /// leaves them out, or the server's copy would bring them back during the offer.
    private(set) var hidden: Set<String> = []

    func offer(_ message: String, icon: String, hiding id: String? = nil, undo: @escaping () -> Void,
               commit: @escaping @MainActor () async -> Void = {}) {
        commitNow()
        if let id { hidden.insert(id) }
        offer = Offer(message: message, icon: icon, hiding: id, undo: undo, commit: commit)
        Announce.say(message)
    }

    func undo() {
        guard let current = offer else { return }
        offer = nil
        if let id = current.hiding { hidden.remove(id) }
        current.undo()
    }

    /// Ends the offer as kept: a pending delete goes to the server.
    func commitNow() {
        guard let current = offer else { return }
        offer = nil
        Task { await self.commit(current) }
    }

    /// Runs the offer's commit; once it is queued, the outbox keeps reloads off the row.
    private func commit(_ current: Offer) async {
        await current.commit()
        if let id = current.hiding { hidden.remove(id) }
    }

    /// Before a sign-out: the offer is kept and sent now, while the session's token is
    /// still in place, waiting at most `limit`, so no network never holds the sign-out up
    /// (a block delete is in the outbox by then and waits there for this account).
    func commitBeforeSignOut(limit: Duration = .seconds(3)) async {
        guard let current = offer else { return }
        offer = nil
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await self.commit(current) }
            group.addTask { try? await Task.sleep(for: limit) }
            await group.next()
            group.cancelAll()
        }
    }

    /// The session ended: an offer still up is dropped, never sent as the next account.
    func drop() {
        offer = nil
        hidden = []
    }

    /// The timer ran out on this offer (a newer one may have replaced it).
    fileprivate func expire(_ id: UUID) {
        if offer?.id == id { commitNow() }
    }
}

/// The offer as a bar with its «تراجع» button.
private struct UndoToast: View {
    @EnvironmentObject var lang: LanguageManager
    let offer: UndoCenter.Offer

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: offer.icon).foregroundColor(Theme.Colors.ice)
            Text(offer.message)
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.text)
                .lineLimit(1)
            Spacer(minLength: 0)
            Button(lang.s("blocks.undo")) { withAnimation { UndoCenter.shared.undo() } }
                .font(Theme.Typography.strong)
                .foregroundColor(Theme.Colors.ice)
        }
        .padding(.horizontal, Theme.Spacing.md)
        .frame(minHeight: 52)
        .cardSurface(corner: Theme.Corner.round, fill: Theme.Colors.surface2)
        .shadow(color: Theme.Colors.home.opacity(0.5), radius: 12, y: 4)
        .padding(.horizontal, Theme.Spacing.lg)
        .transition(.move(edge: .bottom).combined(with: .opacity))
        .task(id: offer.id) {
            try? await Task.sleep(for: .seconds(4))
            withAnimation { UndoCenter.shared.expire(offer.id) }
        }
    }
}

private struct UndoOverlay: ViewModifier {
    @ObservedObject private var center = UndoCenter.shared
    let bottom: CGFloat

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                if let offer = center.offer {
                    UndoToast(offer: offer).padding(.bottom, bottom)
                }
            }
            .animation(Animation.sandy.reduced, value: center.offer?.id)
    }
}

extension View {
    /// Shows the current undo offer at the bottom.
    func undoOverlay(bottom: CGFloat = 0) -> some View {
        modifier(UndoOverlay(bottom: bottom))
    }
}
