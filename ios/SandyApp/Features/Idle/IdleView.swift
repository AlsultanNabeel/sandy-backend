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
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice).listRowBackground(Color.clear)
            }
            if let s = store.settings {
                controls(s)
                personal(s)
                moments(s)
                moves(s)
            }
        }
        .disabled(store.working)
        .overlay { if store.loading && store.settings == nil { ProgressView() } }
        .navigationTitle(lang.s("idle.title"))
        .navigationBarTitleDisplayMode(.inline)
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
            Picker(lang.s("idle.pace"), selection: Binding(
                get: { s.pace },
                set: { pace in
                    Task { await store.change(api: state.api) { try await state.api.setIdle(pace: pace) } }
                })) {
                ForEach(s.paces, id: \.self) { Text(IdleText.pace($0, lang)).tag($0) }
            }
            .pickerStyle(.segmented)
            if let until = s.mutedUntil, until > Date() {
                Button(String(format: lang.s("idle.mutedUntil"), until.formatted(date: .omitted, time: .shortened))) {
                    Task { await store.change(api: state.api) { try await state.api.setIdle(unmute: true) } }
                }
            } else {
                Button(lang.s("idle.muteHour")) {
                    Task { await store.change(api: state.api) { try await state.api.setIdle(muteMinutes: 60) } }
                }
                .disabled(!s.on)
            }
            Button(lang.s("idle.playAny")) {
                Task { await store.act(api: state.api) { try await state.api.playIdleMove(nil) } }
            }
            .disabled(!s.robot)
        } footer: {
            Text(lang.s(s.robot ? "idle.footer" : "idle.noRobot"))
        }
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
            } else {
                HStack {
                    Text(lang.s("idle.birthday"))
                    Spacer()
                    Text(s.birthday.map { "\(AppLocale.number($0.day)) \(IdleText.month($0.month, lang))" }
                         ?? lang.s("idle.noBirthday"))
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                .contentShape(Rectangle())
                .onTapGesture {
                    month = s.birthday?.month ?? 1
                    day = s.birthday?.day ?? 1
                    editingBirthday = true
                }
                .accessibilityAddTraits(.isButton)
                if s.birthday != nil {
                    Button(lang.s("idle.forgetBirthday"), role: .destructive) {
                        Task { await store.act(api: state.api) { try await state.api.forgetIdleBirthday() } }
                    }
                }
            }
            if s.coming != nil {
                Button(lang.s("idle.arrived")) {
                    Task { await store.act(api: state.api) { try await state.api.setIdleComing("arrived") } }
                }
                Button(lang.s("idle.notComing")) {
                    Task { await store.act(api: state.api) { try await state.api.setIdleComing("cancel") } }
                }
            } else {
                Button(lang.s("idle.comingHome")) {
                    Task { await store.act(api: state.api) { try await state.api.setIdleComing("on_way") } }
                }
            }
        }
    }

    /// Her moments, to see one now without waiting hours for it (nothing of his changes).
    private func moments(_ s: IdleSettings) -> some View {
        Section {
            ForEach(s.moments, id: \.self) { moment in
                Button {
                    Task { await store.act(api: state.api) { try await state.api.tryIdleMoment(moment) } }
                } label: {
                    HStack {
                        Text(IdleText.moment(moment, lang)).foregroundColor(Theme.Colors.primaryText)
                        Spacer()
                        Image(systemName: "play.circle.fill").foregroundColor(Theme.Colors.accent)
                    }
                }
                .disabled(!s.robot)
            }
        } header: {
            Text(lang.s("idle.tryHeader"))
        }
    }

    private func moves(_ s: IdleSettings) -> some View {
        Section {
            ForEach(s.moves) { move in
                if move.unlocked {
                    // One button for each move: a press plays it on the robot now.
                    Button {
                        Task { await store.act(api: state.api) { try await state.api.playIdleMove(move.name) } }
                    } label: {
                        HStack {
                            Text(move.label).foregroundColor(Theme.Colors.primaryText)
                            Spacer()
                            Image(systemName: "play.circle.fill").foregroundColor(Theme.Colors.accent)
                        }
                    }
                    .disabled(!s.robot)
                } else {
                    HStack {
                        Text(move.label).foregroundColor(Theme.Colors.secondaryText)
                        Spacer()
                        Label(IdleText.locked(move, days: s.days, lang), systemImage: "lock")
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.secondaryText)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        } header: {
            Text(String(format: lang.s("idle.movesHeader"),
                        AppLocale.number(s.moves.filter(\.unlocked).count), AppLocale.number(s.moves.count)))
        }
    }
}
