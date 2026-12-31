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
            if !store.done.isEmpty { SandyNotice(store.done, kind: .info) }
            if store.open.isEmpty && !store.loading {
                EmptyStage(line: lang.s("learning.suggestionsEmpty"))
            }
            ForEach(store.open) { offer($0) }
            QuietNote(String(format: lang.s("learning.today"), number(store.today.offered), number(store.today.max)))
            weeklySection
            past("learning.accepted", store.accepted)
            past("learning.unwanted", store.unwanted)
        }
        .overlay { if store.loading && store.suggestions.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("learning.suggestionsTitle"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    /// One thing she offers: her question, and his three answers.
    private func offer(_ s: Suggestion) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(alignment: .top, spacing: Theme.Spacing.gap) {
                SandyAvatar(size: 40, mood: "curious")
                Text(s.text)
                    .font(Theme.Typography.strong)
                    .foregroundColor(Theme.Colors.eye)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
            }
            HStack(spacing: Theme.Spacing.sm) {
                SandyButton(title: lang.s("learning.doIt")) {
                    answer(s.id) { await store.accept(id: s.id, api: state.api) }
                }
                SandyButton(title: lang.s("learning.no"), weight: .second) {
                    answer(s.id) { await store.refuse(id: s.id, never: false, api: state.api) }
                }
            }
            Button(lang.s("learning.never")) {
                answer(s.id) { await store.refuse(id: s.id, never: true, api: state.api) }
            }
            .buttonStyle(.sandyLink)
        }
        .disabled(answering == s.id)
        .padding(Theme.Spacing.md)
        .cardSurface()
    }

    /// What was set up, and what he did not want: to read only.
    @ViewBuilder private func past(_ title: String, _ list: [Suggestion]) -> some View {
        if !list.isEmpty {
            CardGroup(title: lang.s(title), icons: false) { ForEach(list) { SandyRow(title: $0.text, dimmed: true) } }
                .padding(.top, Theme.Spacing.lg)
        }
    }

    /// His weekly summary: on or off, its day and its time; each change saved at once.
    private var weeklySection: some View {
        CardGroup(title: lang.s("learning.weeklyTitle"), note: lang.s("learning.weeklyNote"), icons: false) {
            Toggle(isOn: Binding(
                get: { store.weekly.on },
                set: { on in
                    save(on ? WeeklySummary(on: true, weekday: store.weekly.weekday ?? Self.firstDay,
                                            at: store.weekly.at ?? Self.firstTime) : .off)
                })) { SandyRow(title: lang.s("learning.weeklyOn")) }
            if store.weekly.on {
                SandyRow(title: lang.s("learning.weeklyDay")) {
                    Picker(lang.s("learning.weeklyDay"), selection: Binding(
                        get: { store.weekly.weekday ?? Self.firstDay },
                        set: { save(WeeklySummary(on: true, weekday: $0, at: store.weekly.at)) })) {
                        ForEach(1...7, id: \.self) { Text(lang.s("learning.day\($0)")).tag($0) }
                    }
                    .labelsHidden()
                }
                SandyRow(title: lang.s("learning.weeklyTime")) {
                    DatePicker(lang.s("learning.weeklyTime"), selection: Binding(
                        get: { Self.date(store.weekly.at ?? Self.firstTime) },
                        set: { save(WeeklySummary(on: true, weekday: store.weekly.weekday, at: Self.clock($0))) }),
                               displayedComponents: .hourAndMinute)
                        .labelsHidden()
                }
            }
        }
        .padding(.top, Theme.Spacing.lg)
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

    private func answer(_ id: String, _ work: @escaping () async -> Void) {
        answering = id
        Task {
            await work()
            answering = nil
        }
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}
