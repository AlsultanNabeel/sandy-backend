import SwiftUI

/// Focus (owner, 14 Dec), opened from Today's «تركيز» button: her, the time as the screen's one
/// number, what he is working on, and the one button. The numbers open a sheet to change them. Start
/// and end scenes show only with the scenes switch on. This week's focus (sessions under a minute
/// don't count) is on the row of the past sessions (owner, 16 Dec).
struct FocusView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    /// The scenes for the start and end line, read only (only with the switch on).
    @StateObject private var robot = RobotStore()
    @State private var week: FocusWeek?

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.xl) {
                TimerSection(scenes: state.showsScenes ? robot.scenes : [], ended: { Task { await loadWeek() } })
                historyRow.padding(.horizontal, Theme.Spacing.lg)
            }
            .padding(.bottom, Theme.Spacing.xl)
        }
        .scrollBounceBehavior(.basedOnSize)
        .background(SandyBackground())
        .pullToRefresh {
            await loadWeek()
            if state.showsScenes { await robot.load(api: state.api) }
        }
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .task { await loadWeek() }
        .task(id: state.showsScenes) { if state.showsScenes { await robot.load(api: state.api) } }
    }

    /// The past sessions, on a page of their own with search and grouping.
    private var historyRow: some View {
        NavigationLink { FocusHistoryView() } label: {
            SandyRow(icon: "chart.bar", title: lang.s("focus.history.title"), detail: weekLine)
        }
        .buttonStyle(.plain)
    }

    private var weekLine: String? {
        week.map { $0.minutes > 0 ? String(format: lang.s("focus.week.line"), AppLocale.minutes($0.minutes))
                                  : lang.s("focus.week.none") }
    }

    private func loadWeek() async {
        // The server's most (200), so a busy week is counted whole.
        guard let history = try? await state.api.getFocusHistory(limit: 200) else { return }
        withAnimation(Animation.easeInOut(duration: 0.25).reduced) {
            week = FocusWeek.make(history)
        }
    }
}

// MARK: - The timer

private struct TimerSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    let scenes: [DeviceScene]
    /// A session ended here (finished or cancelled): the week line reads again.
    let ended: () -> Void
    @Environment(\.scenePhase) private var scenePhase

    @State private var status = FocusStatus()
    @State private var clock = FocusClock()
    @State private var now = Date()
    @State private var notice = ""

    // A new session
    @State private var label = ""
    @State private var focusMin = 25
    @State private var breakMin = 5
    @State private var cycles = 4
    @State private var startScene = ""
    @State private var endScene = ""
    @State private var busy = false
    @State private var editingNumbers: Ask?
    @FocusState private var typing: Bool

    private let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(spacing: Theme.Spacing.lg) {
            SandyScene(mood: status.isBreak ? "calm" : status.active ? "focused" : "idle")
            Group {
                StageWords(caption: caption, title: clockText(status.active ? left : focusMin * 60), isNumber: true,
                           line: status.active ? status.label : nil)
                    .monospacedDigit()
                if status.active { running } else { setup }
                if !notice.isEmpty { SandyNotice(notice, kind: .gentleWarning) }
            }
            .padding(.horizontal, Theme.Spacing.lg)
        }
        .frame(maxWidth: .infinity)
        .animation(Animation.sandy.reduced, value: status.active)
        .onReceive(tick) { _ in
            now = Date()
            // The phase ended: the server says what comes next.
            if status.active && clock.shouldRefresh(at: now) { Task { await refresh() } }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await refresh() } }
        }
        .task { await refresh() }
        // «إنهاء» from the Dynamic Island or the lock screen: follow it here.
        .onReceive(FocusLiveActivity.shared.changed) { _ in
            Task { await refresh() }
        }
        .smallSheet(item: $editingNumbers) { _, close in
            FocusNumbersCard(focusMin: $focusMin, breakMin: $breakMin, cycles: $cycles, dismiss: close)
        }
    }

    /// What the time over which it stands is: focus, or break, and which round.
    private var caption: String {
        guard status.active else { return lang.s("tabs.focus") }
        return lang.s(status.isBreak ? "focus.timer.phaseBreak" : "focus.timer.phaseFocus") + " · "
            + String(format: lang.s("focus.line.cycle"), AppLocale.number(status.cycleIdx),
                     AppLocale.number(status.cycles))
    }

    private var numbersLine: String {
        String(format: lang.s("focus.line.numbers"), AppLocale.minutes(focusMin, short: true),
               AppLocale.minutes(breakMin, short: true), AppLocale.number(cycles))
    }

    private var setup: some View {
        VStack(spacing: Theme.Spacing.sm) {
            TextField(lang.s("focus.timer.label"), text: $label)
                .focused($typing)
                .multilineTextAlignment(.center)
                .submitLabel(.done)
                .sandyField()

            // Only with the scenes switch on (`ScenesAccess`); off, the session has none.
            if !scenes.isEmpty {
                HStack(spacing: Theme.Spacing.sm) {
                    sceneMenu(lang.s("focus.timer.scene"), $startScene)
                    sceneMenu(lang.s("focus.timer.endScene"), $endScene)
                }
            }

            SandyButton(title: lang.s("focus.timer.start"), isLoading: busy) { Task { await start() } }
            Button(numbersLine) {
                typing = false
                Haptics.play(.selection)
                editingNumbers = Ask(id: "numbers")
            }
            .buttonStyle(.sandyLink)
            .accessibilityHint(lang.s("focus.numbers.hint"))
        }
    }

    private var running: some View {
        VStack(spacing: Theme.Spacing.sm) {
            FillLine(share: 1 - progress)
                .animation(Animation.linear(duration: 0.5).reduced, value: progress)
                .padding(.bottom, Theme.Spacing.sm)
            SandyButton(title: lang.s("focus.timer.finish"), isLoading: busy) { Task { await stop(cancel: false) } }
            Button(lang.s("focus.timer.cancel")) { Task { await stop(cancel: true) } }
                .buttonStyle(.sandyLink)
                .disabled(busy)
        }
    }

    private func sceneMenu(_ title: String, _ value: Binding<String>) -> some View {
        Menu {
            Picker(title, selection: value) {
                Text(lang.s("focus.timer.noScene")).tag("")
                ForEach(scenes) { sc in Text(sc.label).tag(sc.name) }
            }
        } label: {
            Text(scenes.first { $0.name == value.wrappedValue }?.label ?? title).chip()
        }
    }

    /// Seconds left in this phase, from its end.
    private var left: Int { clock.remaining(at: now) }

    /// How much of this phase is left, 0...1.
    private var progress: Double {
        guard status.totalSec > 0 else { return 0 }
        return Double(left) / Double(status.totalSec)
    }

    private func clockText(_ sec: Int) -> String {
        AppLocale.number(max(0, sec) / 60, minDigits: 2) + ":" + AppLocale.number(max(0, sec) % 60, minDigits: 2)
    }

    private func refresh() async {
        do {
            let wasActive = status.active
            let next = try await state.api.getFocusStatus()
            if notice == lang.s("focus.timer.unknown") { notice = "" }
            status = next
            now = Date()
            clock.endsAt = next.active
                ? next.phaseEndsAt ?? now.addingTimeInterval(TimeInterval(next.remainingSec)) : nil
            clock.refreshed()
            // الجلسة خلصت لحالها (آخر دورة) — مش بكبسة إلغاء: هزّة نجاح.
            if wasActive && !next.active && !busy { Haptics.play(.success); ended() }
            // الجزيرة الديناميكية/شاشة القفل تتبع حالة الخادم.
            FocusLiveActivity.shared.sync(next)
        } catch {
            clock.refreshed()
            // «Start» over a session that may be running: say it is not known.
            if !status.active, !error.isCancellation { notice = lang.s("focus.timer.unknown") }
        }
    }

    private func start() async {
        busy = true; notice = ""; typing = false
        do {
            try await state.api.startFocus(APIClient.FocusStart(
                focus_min: focusMin, break_min: breakMin, cycles: cycles,
                scene: startScene, end_scene: endScene, label: label))
            await refresh()
        } catch {
            notice = lang.s((error as? APIError)?.code == "already_active"
                            ? "focus.timer.alreadyActive" : "focus.timer.startError")
        }
        busy = false
    }

    private func stop(cancel: Bool) async {
        busy = true
        do {
            try await state.api.stopFocus(cancel: cancel)
            if !cancel { Haptics.play(.success) }
            await refresh()
            ended()
        } catch {
            notice = lang.s("focus.timer.stopError")
        }
        busy = false
    }
}

/// The session's numbers in a sheet: minutes of focus, of break, and how many rounds.
private struct FocusNumbersCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Binding var focusMin: Int
    @Binding var breakMin: Int
    @Binding var cycles: Int
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(lang.s("focus.numbers.title"))
            row("focus.numbers.focus", $focusMin, 5...120, step: 5)
            row("focus.numbers.break", $breakMin, 0...30, step: 1)
            row("focus.numbers.cycles", $cycles, 1...8, step: 1)
            SandyButton(title: lang.s("common.done"), action: dismiss)
        }
    }

    private func row(_ key: String, _ value: Binding<Int>, _ range: ClosedRange<Int>, step: Int) -> some View {
        HStack {
            Text(lang.s(key))
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.text)
            Spacer()
            Text(AppLocale.number(value.wrappedValue))
                .font(Theme.Typography.answer)
                .foregroundColor(Theme.Colors.text)
                .monospacedDigit()
                .contentTransition(.numericText())
                .frame(minWidth: 44)
                .accessibilityHidden(true)
            Stepper(lang.s(key), value: value, in: range, step: step)
                .labelsHidden()
                .onChange(of: value.wrappedValue) { _, _ in Haptics.play(.selection) }
                .accessibilityLabel(lang.s(key))
                .accessibilityValue(AppLocale.number(value.wrappedValue))
        }
        .frame(minHeight: 44)
    }
}
