import SwiftUI

/// What Sandy noticed he does again and again, and offers to do on her own: one for each
/// with her question and three answers («اعمليها», «لأ», «ولا مرة»); below, what was set up
/// and what he did not want, to read only; between them his weekly summary's switch, day and time.
/// Opened from Profile, `sandy://suggestions` or the weekly summary's push.
struct SuggestionsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = SuggestionsStore()
    @State private var answering: String?

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if !store.done.isEmpty {
                SandyNotice(store.done, kind: .info)
            }
            Section {
                if store.open.isEmpty && !store.loading {
                    EmptyStage(line: lang.s("learning.suggestionsEmpty"))
                }
                ForEach(store.open) { offer($0) }
                QuietNote(String(format: lang.s("learning.today"), number(store.today.offered),
                            number(store.today.max)))
            }
            weeklySection
            if !store.accepted.isEmpty {
                SandySection(lang.s("learning.accepted")) {
                    ForEach(store.accepted) { quiet($0) }
                }
            }
            if !store.unwanted.isEmpty {
                SandySection(lang.s("learning.unwanted")) {
                    ForEach(store.unwanted) { quiet($0) }
                }
            }
        }
        .overlay { if store.loading && store.suggestions.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("learning.suggestionsTitle"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    /// One thing she offers: her beside the newest, her question, and his three answers.
    private func offer(_ s: Suggestion) -> some View {
        VStack(spacing: Theme.Spacing.sm) {
            if s.id == store.open.first?.id { SandyFigure(size: 180, mood: "curious").accessibilityHidden(true) }
            Text(s.text)
                .font(Theme.Typography.answer)
                .foregroundColor(Theme.Colors.eye)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, Theme.Spacing.sm)
            SandyButton(title: lang.s("learning.doIt")) {
                answer(s.id) { await store.accept(id: s.id, api: state.api) }
            }
            SandyButton(title: lang.s("learning.no"), weight: .second) {
                answer(s.id) { await store.refuse(id: s.id, never: false, api: state.api) }
            }
            Button(lang.s("learning.never")) {
                answer(s.id) { await store.refuse(id: s.id, never: true, api: state.api) }
            }
            .buttonStyle(.sandyLink)
        }
        .frame(maxWidth: .infinity)
        .disabled(answering == s.id)
        .padding(.vertical, Theme.Spacing.md)
    }

    /// His weekly summary: on or off, its day and its time; each change saved at once.
    private var weeklySection: some View {
        SandySection(lang.s("learning.weeklyTitle")) {
            Toggle(lang.s("learning.weeklyOn"), isOn: Binding(
                get: { store.weekly.on },
                set: { on in
                    save(on ? WeeklySummary(on: true, weekday: store.weekly.weekday ?? Self.firstDay,
                                            at: store.weekly.at ?? Self.firstTime) : .off)
                }))
            if store.weekly.on {
                Picker(lang.s("learning.weeklyDay"), selection: Binding(
                    get: { store.weekly.weekday ?? Self.firstDay },
                    set: { save(WeeklySummary(on: true, weekday: $0, at: store.weekly.at)) })) {
                    ForEach(1...7, id: \.self) { Text(lang.s("learning.day\($0)")).tag($0) }
                }
                DatePicker(lang.s("learning.weeklyTime"), selection: Binding(
                    get: { Self.date(store.weekly.at ?? Self.firstTime) },
                    set: { save(WeeklySummary(on: true, weekday: store.weekly.weekday, at: Self.clock($0))) }),
                           displayedComponents: .hourAndMinute)
            }
            QuietNote(lang.s("learning.weeklyNote"))
        }
    }

    /// What the switch starts at; he picks his own right below it.
    private static let firstDay = 6
    private static let firstTime = "18:00"

    private static func date(_ clock: String) -> Date {
        let parts = clock.split(separator: ":").compactMap { Int($0) }
        return Calendar.current.date(bySettingHour: parts.first ?? 18, minute: parts.last ?? 0,
                                     second: 0, of: Date()) ?? Date()
    }

    private static func clock(_ date: Date) -> String {
        let c = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    private func save(_ wanted: WeeklySummary) {
        Task { await store.setWeekly(wanted, api: state.api) }
    }

    private func quiet(_ s: Suggestion) -> some View {
        QuietNote(s.text)
    }

    private func answer(_ id: String, _ work: @escaping () async -> Void) {
        answering = id
        Task {
            await work()
            answering = nil
        }
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}
