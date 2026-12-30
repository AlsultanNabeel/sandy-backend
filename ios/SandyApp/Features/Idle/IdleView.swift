import SwiftUI

/// «حركات ساندي» (owner, 16 Dec): her small moves on the robot between tasks. His controls first
/// (on or off, how often, quiet for an hour), then his birthday and his way home, then every move
/// with the day it unlocks; each unlocked one is a button that plays it on the robot now. Her moments (boredom,
/// a welcome, a glance, an occasion) can be tried now too, to see them without waiting. The same settings
/// the chat and the call change, read from the server each time the page opens.
struct IdleView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = IdleStore()
    @State private var month = 1
    @State private var day = 1
    @State private var editingBirthday = false

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice)
            }
            if let s = store.settings {
                controls(s)
                personal(s)
                moments(s)
                moves(s)
            }
        }
        .disabled(store.working)
        .overlay { if store.loading && store.settings == nil { LoadingDots() } }
        .navigationTitle(lang.s("idle.title"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func controls(_ s: IdleSettings) -> some View {
        Section {
            Toggle(lang.s("idle.on"), isOn: Binding(
                get: { s.on },
                set: { on in Task { await store.change(api: state.api) { try await state.api.setIdle(on: on) } } }))
            Toggle(lang.s("idle.talk"), isOn: Binding(
                get: { s.talk },
                set: { talk in
                    Task { await store.change(api: state.api) { try await state.api.setIdle(talk: talk) } }
                }))
            GroupLabel(title: lang.s("idle.pace"))
            SandySegments(options: s.paces.map { ($0, IdleText.pace($0, lang)) }, picked: Binding(
                get: { s.pace }, set: { setPace($0) }))
            SandyButton(title: lang.s("idle.playAny")) {
                Task { await store.act(api: state.api) { try await state.api.playIdleMove(nil) } }
            }
            .disabled(!s.robot)
            if let until = s.mutedUntil, until > Date() {
                SandyButton(title: String(format: lang.s("idle.mutedUntil"),
                                          until.formatted(date: .omitted, time: .shortened)), weight: .second) {
                    Task { await store.change(api: state.api) { try await state.api.setIdle(unmute: true) } }
                }
            } else {
                SandyButton(title: lang.s("idle.muteHour"), weight: .second) {
                    Task { await store.change(api: state.api) { try await state.api.setIdle(muteMinutes: 60) } }
                }
                .disabled(!s.on)
            }
            QuietNote(lang.s(s.robot ? "idle.footer" : "idle.noRobot"))
        }
    }

    private func setPace(_ pace: String) {
        Task { await store.change(api: state.api) { try await state.api.setIdle(pace: pace) } }
    }

    private func personal(_ s: IdleSettings) -> some View {
        Section {
            if editingBirthday {
                Picker(lang.s("idle.month"), selection: $month) {
                    ForEach(1...12, id: \.self) { Text(IdleText.month($0, lang)).tag($0) }
                }
                Stepper(String(format: lang.s("idle.day"), AppLocale.number(day)), value: $day, in: 1...31)
                Button(lang.s("idle.saveBirthday")) {
                    editingBirthday = false
                    Task { await store.act(api: state.api) { try await state.api.setIdleBirthday(month: month,
                                                                                                 day: day) } }
                }
                .buttonStyle(.sandySecond)
            } else {
                SandyRow(icon: "birthday.cake", title: lang.s("idle.birthday"),
                         value: s.birthday.map { "\(AppLocale.number($0.day)) \(IdleText.month($0.month, lang))" }
                             ?? lang.s("idle.noBirthday"))
                .onTapGesture {
                    month = s.birthday?.month ?? 1
                    day = s.birthday?.day ?? 1
                    editingBirthday = true
                }
                .accessibilityAddTraits(.isButton)
                if s.birthday != nil {
                    Button(lang.s("idle.forgetBirthday")) {
                        Task { await store.act(api: state.api) { try await state.api.forgetIdleBirthday() } }
                    }
                    .buttonStyle(.sandyLink)
                }
            }
            if s.coming != nil {
                coming("idle.arrived", "arrived", .second)
                coming("idle.notComing", "cancel", .link)
            } else {
                coming("idle.comingHome", "on_way", .second)
            }
        }
    }

    private func coming(_ key: String, _ word: String, _ weight: SandyButtonStyle.Weight) -> some View {
        Button(lang.s(key)) {
            Task { await store.act(api: state.api) { try await state.api.setIdleComing(word) } }
        }
        .buttonStyle(.sandy(weight))
    }

    /// Her moments, to see one now without waiting hours for it (nothing of his changes).
    private func moments(_ s: IdleSettings) -> some View {
        SandySection(lang.s("idle.tryHeader")) {
            ForEach(s.moments, id: \.self) { moment in
                tryRow(IdleText.moment(moment, lang), robot: s.robot) { try await state.api.tryIdleMoment(moment) }
            }
        }
    }

    private func moves(_ s: IdleSettings) -> some View {
        SandySection(String(format: lang.s("idle.movesHeader"),
                            AppLocale.number(s.moves.filter(\.unlocked).count), AppLocale.number(s.moves.count))) {
            ForEach(s.moves) { move in
                if move.unlocked {
                    tryRow(move.label, robot: s.robot) { try await state.api.playIdleMove(move.name) }
                } else {
                    SandyRow(icon: "lock", title: move.label, detail: IdleText.locked(move, days: s.days, lang),
                             dimmed: true)
                        .accessibilityElement(children: .combine)
                }
            }
        }
    }

    /// One thing she can do on the robot: a press plays it now.
    private func tryRow(_ title: String, robot: Bool, _ play: @escaping () async throws -> IdleOutcome) -> some View {
        Button { Task { await store.act(api: state.api, play) } } label: { SandyRow(icon: "play", title: title) }
            .buttonStyle(.plain)
            .disabled(!robot)
    }
}
