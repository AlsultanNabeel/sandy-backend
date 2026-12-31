import SwiftUI

/// The radio is the account's when its switch is on (`/api/features` `on`).
enum RadioAccess {
    static let flag = "radio"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// The station playing on the phone, over the tabs like the call's bar: its name, stop, change,
/// and the sleep timer when one is set. The buttons go to the server (`POST /api/radio`), which
/// answers with what the phone does.
struct RadioBar: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var radio: RadioPlayer
    @State private var busy = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { context in
            PlayingBar(icon: "dot.radiowaves.left.and.right", title: radio.station?.name ?? "",
                       line: radio.stopAt.map { Self.sleepLine(until: $0, now: context.date) }) {
                button("forward", key: "radio.next", action: "next")
                button("stop", key: "radio.stop", action: "stop")
            }
        }
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }

    /// «Off in 25 min», the minutes rounded up.
    static func sleepLine(until stopAt: Date, now: Date) -> String {
        let minutes = max(0, Int((stopAt.timeIntervalSince(now) / 60).rounded(.up)))
        return String(format: L10nRadio.s("sleepLeft"), minutes.formatted(.number.locale(AppLocale.current)))
    }

    private func button(_ icon: String, key: String, action: String) -> some View {
        Button { press(action) } label: { Image(systemName: icon).roundButton() }
        .disabled(busy)
        .accessibilityLabel(lang.s(key))
    }

    private func press(_ action: String) {
        busy = true
        if action == "stop" { radio.stop() }   // at once: the server's answer only confirms it
        Task {
            defer { busy = false }
            do {
                let out = try await state.api.radio(action)
                if let next = out.radio { radio.apply(next) }
            } catch {
                NoticeCenter.shared.post(L10nRadio.s("actFailed"))
            }
        }
    }
}
