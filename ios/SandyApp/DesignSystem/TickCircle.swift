import SwiftUI

/// The circle that ticks a thing done. Ticked, the check shows first (and the row strikes its
/// text through `ticking`), then `action` runs and the row slides away. Unticking a done one
/// runs at once. With Reduce Motion there is no wait.
struct TickCircle: View {
    @EnvironmentObject var lang: LanguageManager
    let checked: Bool
    let color: Color
    @Binding var ticking: Bool
    var size: CGFloat = Theme.Icon.lg
    let action: () -> Void

    var body: some View {
        let on = checked || ticking
        Button(action: tick) {
            Image(systemName: on ? "checkmark.circle.fill" : "circle")
                .scaledFont(size)
                .foregroundColor(on ? Theme.Colors.success : color)
                .contentTransition(.symbolEffect(.replace))
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityLabel(lang.s(on ? "a11y.markOpen" : "a11y.markDone"))
    }

    private func tick() {
        guard !ticking else { return }
        Haptics.play(.selection)
        if checked { return action() }
        withAnimation(Animation.spring(response: 0.3, dampingFraction: 0.7).reduced) { ticking = true }
        Task { @MainActor in
            if !UIAccessibility.isReduceMotionEnabled { try? await Task.sleep(for: .milliseconds(450)) }
            withAnimation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced) { action() }
            ticking = false
        }
    }
}
