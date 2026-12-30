import SwiftUI

/// The developer screen: which server the app talks to, and the owner's trace and cost
/// pages. Shown when `DeveloperAccess` says so (Profile, and the staging badge).
struct DeveloperView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var switching = false
    @State private var unsent = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                server
                if state.stage == .chat {
                    VStack(spacing: Theme.Spacing.sm) {
                        row("list.bullet.rectangle", "developer.traces") { TracesView() }
                        row("dollarsign.circle", "developer.costs") { CostsView() }
                        if state.showsRadio {
                            row("dot.radiowaves.left.and.right", "radio.health") { RadioHealthView() }
                        }
                    }
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("developer.title"))
    }

    private var server: some View {
        SandyGroup(title: lang.s("developer.server"),
                   note: lang.s(switching ? "developer.switching" : "developer.serverNote")) {
            SandySegments(options: Backend.Server.allCases.map { ($0, lang.s("developer.\($0.rawValue)")) },
                          picked: Binding(get: { state.server }, set: { switchTo($0) }))
                .disabled(switching)
            if unsent { SandyNotice(lang.s("developer.unsent"), kind: .gentleWarning) }
        }
    }

    private func switchTo(_ target: Backend.Server) {
        guard target != state.server, !switching else { return }
        switching = true
        unsent = false
        Task {
            let outcome = await state.switchServer(to: target)
            unsent = outcome == .unsent
            switching = false
        }
    }

    private func row<Destination: View>(_ icon: String, _ titleKey: String,
                                        @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) { SandyRow(icon: icon, title: lang.s(titleKey)) }
            .buttonStyle(.plain)
    }
}

/// Shown over every screen while the app is on staging; tapping it opens the developer
/// screen, so the way back is there even signed out.
struct StagingBadge: View {
    @EnvironmentObject var lang: LanguageManager
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            Text(lang.s("developer.badge"))
                .font(Theme.Typography.label)
                .foregroundColor(Theme.Colors.home)
                .padding(.horizontal, Theme.Spacing.sm)
                .padding(.vertical, 3)
                .background(Capsule().fill(Theme.Colors.warning))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(lang.s("developer.staging"))
        .sheet(isPresented: $open) {
            NavigationStack { DeveloperView() }
        }
    }
}
