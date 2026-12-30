import SwiftUI

/// What stands in the way of a call with her: a line for each fault her heartbeat carries that
/// he can act on (`RobotFault`), only while she is online (an offline board's faults are its
/// last heartbeat's, not hers now). Over them, what the last thing he did came to.
struct RobotNotices: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    let node: RobotLiveNode

    var body: some View {
        let warnings = node.online
            ? (node.powerWeak ? ["robot.live.powerWeak"] : []) + node.faults.map(RobotFault.lineKey) : []
        if !warnings.isEmpty || !store.notice.isEmpty {
            VStack(spacing: Theme.Spacing.sm) {
                if !store.notice.isEmpty { SandyNotice(store.notice) }
                ForEach(warnings, id: \.self) { SandyNotice(lang.s($0), kind: .gentleWarning) }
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

    @State private var asking: Ask?

    var body: some View {
        Button { asking = Ask(id: node.nodeId) } label: {
            SandyRow(icon: "lock", title: lang.s("robot.rekey.button")) {
                if store.rekeying { LoadingDots() }
            }
        }
        .buttonStyle(.plain)
        .disabled(store.rekeying)
        .smallSheet(item: $asking) { _, close in
            ConfirmCard(title: lang.s("robot.rekey.ask"), note: lang.s("robot.rekey.askNote"),
                        action: lang.s("robot.rekey.confirm"), dismiss: close) {
                Task { await store.rekey(api: state.api, nodeId: node.nodeId) }
            }
        }
    }
}
