import Foundation
import Network

extension Notification.Name {
    /// The phone has a connection again (posted on the main actor, on every update that has one).
    static let sandyBackOnline = Notification.Name("sandyBackOnline")
}

/// The phone's network, watched once for the whole app: the outbox and a chat line written
/// offline send when it comes back (`sandyBackOnline`).
final class NetworkPath {
    static let shared = NetworkPath()
    private let monitor = NWPathMonitor()

    private init() {
        monitor.pathUpdateHandler = { path in
            guard path.status == .satisfied else { return }
            Task { @MainActor in NotificationCenter.default.post(name: .sandyBackOnline, object: nil) }
        }
        monitor.start(queue: DispatchQueue(label: "sandy.network.path"))
    }

    /// Starts watching (the first call; later ones do nothing).
    static func watch() { _ = shared }
}
