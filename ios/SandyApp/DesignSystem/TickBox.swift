import SwiftUI

/// The round box that ticks a thing done. Ticked, the check shows first
/// (and the row strikes its text through `ticking`), then `action` runs and the row slides away.
/// Unticking a done one runs at once. With Reduce Motion there is no wait.
struct TickBox: View {
    @EnvironmentObject var lang: LanguageManager
    let checked: Bool
    @Binding var ticking: Bool
    let action: () -> Void

    var body: some View {
        let on = checked || ticking
        Button(action: tick) { TickMark(on: on) }
            .buttonStyle(PressScale())
            .accessibilityLabel(lang.s(on ? "a11y.markOpen" : "a11y.markDone"))
    }

    private func tick() {
        guard !ticking else { return }
        Haptics.play(.selection)
        if checked { return action() }
        withAnimation(Animation.sandy.reduced) { ticking = true }
        Task { @MainActor in
            if !UIAccessibility.isReduceMotionEnabled { try? await Task.sleep(for: .milliseconds(800)) }
            withAnimation(Animation.sandy.reduced) { action() }
            ticking = false
        }
    }
}

/// The box itself, 44 points to the finger.
struct TickMark: View {
    let on: Bool
    @ScaledMetric(relativeTo: .body) private var side: CGFloat = 26

    var body: some View {
        ZStack {
            Circle().fill(on ? Theme.Colors.body : .clear)
            Circle().strokeBorder(on ? .clear : Theme.Colors.ice, lineWidth: 2)
            if on {
                Image(systemName: "checkmark")
                    .font(.system(size: side * 0.5, weight: .bold))
                    .foregroundColor(Theme.Colors.eye)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .frame(width: side, height: side)
        .scaleEffect(on ? 1.06 : 1)
        .frame(minWidth: 44, minHeight: 44)
        .contentShape(Rectangle())
    }
}
