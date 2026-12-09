import Foundation

/// Her live lines («عم دوّر على أسعار آيفون…») one after another, each on screen at least `hold`
/// so it can be read: a line coming sooner waits, and only the newest waiting one is shown.
/// VoiceOver says each line shown (`Announce`); the screens fade them with Reduce Motion honoured.
@MainActor
final class StepPacer {
    static let defaultHold: Duration = .milliseconds(600)

    private let hold: Duration
    private let clock = ContinuousClock()
    private var shownAt: ContinuousClock.Instant?
    private var next: (text: String, show: @MainActor (String) -> Void)?
    private var waiting: Task<Void, Never>?

    init(hold: Duration = StepPacer.defaultHold) {
        self.hold = hold
    }

    /// Shows `text` through `show` now, or once the line on screen has had its time.
    func say(_ text: String, show: @escaping @MainActor (String) -> Void) {
        next = (text, show)
        guard waiting == nil else { return }
        if let at = shownAt, clock.now < at + hold {
            waiting = Task { [weak self, hold, clock] in
                try? await clock.sleep(until: at + hold)
                guard let self, !Task.isCancelled else { return }
                self.waiting = nil
                self.flush()
            }
        } else {
            flush()
        }
    }

    /// The reply came or stopped: nothing waiting is shown after it.
    func stop() {
        waiting?.cancel()
        waiting = nil
        next = nil
        shownAt = nil
    }

    private func flush() {
        guard let line = next else { return }
        next = nil
        shownAt = clock.now
        line.show(line.text)
        Announce.say(line.text)
    }
}
