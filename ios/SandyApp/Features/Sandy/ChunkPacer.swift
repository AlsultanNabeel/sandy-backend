import SwiftUI

/// Hands on the newest of many quick steps, the first at once and then one every `gap`.
@MainActor
final class ChunkPacer {
    static let gap: Duration = .milliseconds(66)
    private let show: (String) -> Void
    private var waiting: String?
    private var timer: Task<Void, Never>?

    init(show: @escaping (String) -> Void) { self.show = show }

    func take(_ partial: String) {
        waiting = partial
        guard timer == nil else { return }
        flush()
        timer = Task { [weak self] in
            while true {
                try? await Task.sleep(for: Self.gap)
                guard !Task.isCancelled, let self else { return }
                guard self.waiting != nil else { self.timer = nil; return }
                self.flush()
            }
        }
    }

    /// Nothing more is shown: the whole reply is here, or it was stopped.
    func stop() {
        timer?.cancel()
        timer = nil
        waiting = nil
    }

    private func flush() {
        guard let next = waiting else { return }
        waiting = nil
        show(next)
    }
}
