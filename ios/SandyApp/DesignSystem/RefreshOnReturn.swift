import SwiftUI

/// When a screen left open reads again: back from the background (not from a notification
/// pulled over it), and not twice within `gap`.
struct ReturnGate {
    static let gap: TimeInterval = 30
    private var last: Date
    private var away = false

    init(now: Date = Date()) { last = now }

    mutating func left() { away = true }

    /// Back in front: true when it is time to read again.
    mutating func back(now: Date = Date()) -> Bool {
        guard away else { return false }
        away = false
        guard now.timeIntervalSince(last) >= Self.gap else { return false }
        last = now
        return true
    }
}

private struct RefreshOnReturn: ViewModifier {
    let refresh: () async -> Void
    @Environment(\.scenePhase) private var phase
    @State private var gate = ReturnGate()
    @State private var onScreen = false

    func body(content: Content) -> some View {
        content
            .onAppear { onScreen = true }
            .onDisappear { onScreen = false }
            .onChange(of: phase) { _, now in
                if now == .background { gate.left() }
                // One off the screen reads when it is opened again (its `.task`).
                if now == .active, gate.back(), onScreen { Task { await refresh() } }
            }
    }
}

extension View {
    /// What changed while the app was away (by the robot, on another phone) shows on return.
    func refreshOnReturn(_ refresh: @escaping () async -> Void) -> some View {
        modifier(RefreshOnReturn(refresh: refresh))
    }
}
