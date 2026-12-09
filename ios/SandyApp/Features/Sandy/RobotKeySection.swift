import SwiftUI

/// What stands in the way of a call with her, and her key: a line for each fault her heartbeat
/// carries that he can act on (`RobotFault`), and the re-key button, asked first since it
/// changes her pairing (`POST /api/devices/<node_id>/rekey`). What to do next shows in the
/// screen's notice (`RobotStore.rekey`).
struct RobotKeySection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    let node: RobotLiveNode

    @State private var asking = false

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            // An offline board's faults are its last heartbeat's, not hers now.
            if node.online {
                ForEach(node.faults, id: \.self) { fault in
                    SandyNotice(lang.s(RobotFault.lineKey(fault)), kind: .gentleWarning)
                }
            }
            SandyCard {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    Label(lang.s("robot.rekey.title"), systemImage: "key.fill")
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.primaryText)
                    Text(lang.s("robot.rekey.note"))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .fixedSize(horizontal: false, vertical: true)
                    SandyButton(title: lang.s("robot.rekey.button"), systemImage: "key.fill",
                                style: .secondary, isLoading: store.rekeying, fillWidth: true) {
                        asking = true
                    }
                    .disabled(store.rekeying)
                }
            }
        }
        .confirmationDialog(lang.s("robot.rekey.ask"), isPresented: $asking, titleVisibility: .visible) {
            Button(lang.s("robot.rekey.confirm"), role: .destructive) {
                Task { await store.rekey(api: state.api, nodeId: node.nodeId) }
            }
            Button(lang.s("robot.cancel"), role: .cancel) {}
        } message: {
            Text(lang.s("robot.rekey.askNote"))
        }
    }
}
