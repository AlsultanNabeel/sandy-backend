import SwiftUI

/// What stands in the way of a call with her: a line for each fault her heartbeat carries that
/// he can act on (`RobotFault`), only while she is online (an offline board's faults are its
/// last heartbeat's, not hers now).
struct RobotFaultLines: View {
    @EnvironmentObject var lang: LanguageManager
    let node: RobotLiveNode

    var body: some View {
        if node.online && (!node.faults.isEmpty || node.powerWeak) {
            VStack(spacing: Theme.Spacing.sm) {
                if node.powerWeak {
                    SandyNotice(lang.s("robot.live.powerWeak"), kind: .gentleWarning)
                }
                ForEach(node.faults, id: \.self) { fault in
                    SandyNotice(lang.s(RobotFault.lineKey(fault)), kind: .gentleWarning)
                }
            }
        }
    }
}

/// Her key, as a row: asked first in a bubble since it changes her pairing
/// (`POST /api/devices/<node_id>/rekey`). What to do next shows in the screen's notice
/// (`RobotStore.rekey`).
struct RobotRekeyRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    let node: RobotLiveNode

    @State private var asking: BubbleAsk?

    var body: some View {
        Button { asking = BubbleAsk(id: node.nodeId) } label: {
            RobotRow(icon: "key.fill", title: lang.s("robot.rekey.button"), busy: store.rekeying, chevron: false)
        }
        .buttonStyle(.plain)
        .disabled(store.rekeying)
        .bubble(item: $asking) { _, close in
            ConfirmCard(title: lang.s("robot.rekey.ask"), note: lang.s("robot.rekey.askNote"),
                        action: lang.s("robot.rekey.confirm"), dismiss: close) {
                Task { await store.rekey(api: state.api, nodeId: node.nodeId) }
            }
        }
    }
}

/// One row of the robot screen's list: an icon, its name, and where it goes.
struct RobotRow: View {
    let icon: String
    let title: String
    var value: String = ""
    var busy = false
    var chevron = true

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(width: 28)
                .accessibilityHidden(true)
            Text(title)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer(minLength: Theme.Spacing.sm)
            if busy { LoadingDots() }
            if !value.isEmpty {
                Text(value)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .lineLimit(1)
            }
            if chevron {
                Image(systemName: "chevron.forward")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}
