import SwiftUI

/// Focus (owner, 14 Dec), opened from Today's «تركيز» button: one screen. This week's focus in a
/// line on top (sessions under a minute don't count), then the ring with the time and what he is
/// working on in its middle, the numbers as one line that opens a bubble to change them, and the
/// one button. No stats tab. Start and end scenes show only with the scenes switch on, as one
/// line under the numbers. Under the timer, the past sessions by day (owner, 16 Dec).
struct FocusView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    /// The scenes for the start and end line, read only (only with the switch on).
    @StateObject private var robot = RobotStore()
    @State private var week: FocusWeek?
    @State private var log: [FocusLog.Day] = []

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.section) {
                weekLine
                TimerSection(scenes: state.showsScenes ? robot.scenes : [], ended: { Task { await loadWeek() } })
                if !log.isEmpty { FocusHistoryList(days: log) }
            }
            .padding(Theme.Spacing.md)
            .padding(.bottom, Theme.Spacing.xxl)
        }
        .background(SandyBackground())
        .pullToRefresh {
            await loadWeek()
            if state.showsScenes { await robot.load(api: state.api) }
        }
        .navigationTitle(lang.s("tabs.focus"))
        .task { await loadWeek() }
        .task(id: state.showsScenes) { if state.showsScenes { await robot.load(api: state.api) } }
    }

    @ViewBuilder
    private var weekLine: some View {
        if let week {
            Text(week.minutes > 0
                 ? String(format: lang.s("focus.week.line"), AppLocale.minutes(week.minutes))
                 : lang.s("focus.week.none"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentTransition(.numericText())
                .transition(.opacity)
        }
    }

    private func loadWeek() async {
        // The server's most (200), so a busy week is counted whole.
        guard let history = try? await state.api.getFocusHistory(limit: 200) else { return }
        withAnimation(Animation.easeInOut(duration: 0.25).reduced) {
            week = FocusWeek.make(history)
            log = FocusLog.days(history)
        }
    }
}

// MARK: - Past sessions

/// The sessions that ended, by day: the day and its minutes, then each session with what it was
/// on, its minutes and when it began; one he stopped early says so.
private struct FocusHistoryList: View {
    @EnvironmentObject var lang: LanguageManager
    let days: [FocusLog.Day]

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SectionHeader(title: lang.s("focus.history.title"))
            ForEach(days) { day in
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    HStack {
                        Text(dayName(day.day))
                            .font(Theme.Typography.callout)
                            .foregroundColor(Theme.Colors.primaryText)
                        Spacer()
                        Text(AppLocale.minutes(day.minutes, short: true))
                            .font(Theme.Typography.subheadline)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .monospacedDigit()
                    }
                    ForEach(day.entries) { entry in row(entry) }
                }
                .padding(Theme.Spacing.md)
                .sandyCard()
            }
        }
    }

    private func row(_ entry: FocusLog.Entry) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
            Text(AppLocale.dateTime(entry.at, dateStyle: .none, timeStyle: .short))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.tertiaryText)
                .monospacedDigit()
            Text(entry.label.isEmpty ? lang.s("focus.history.noLabel") : entry.label)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
            Spacer(minLength: Theme.Spacing.sm)
            if !entry.completed {
                Text(lang.s("focus.history.stopped"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            Text(AppLocale.minutes(entry.minutes, short: true))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .monospacedDigit()
        }
        .accessibilityElement(children: .combine)
    }

    private func dayName(_ day: Date) -> String {
        let calendar = Calendar.current
        if calendar.isDateInToday(day) { return lang.s("focus.history.today") }
        if calendar.isDateInYesterday(day) { return lang.s("focus.history.yesterday") }
        return AppLocale.dateTime(day, dateStyle: .medium, timeStyle: .none)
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
    @State private var editingNumbers: BubbleAsk?
    @FocusState private var typing: Bool

    private let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(spacing: Theme.Spacing.lg) {
            if !notice.isEmpty {
                SandyNotice(notice, kind: .gentleWarning)
            }
            ring
            if status.active { running } else { setup }
        }
        .frame(maxWidth: .infinity)
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced, value: status.active)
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
        .bubble(item: $editingNumbers) { _, close in
            FocusNumbersCard(focusMin: $focusMin, breakMin: $breakMin, cycles: $cycles, dismiss: close)
        }
    }

    /// The ring: the time left (or the session's length before it starts) and what it is for.
    private var ring: some View {
        ZStack {
            Circle()
                .stroke(Theme.Colors.surface, lineWidth: 12)
            Circle()
                .trim(from: 0, to: status.active ? progress : 1)
                .stroke(status.isBreak ? Theme.Colors.warn : Theme.Colors.accent,
                        style: StrokeStyle(lineWidth: 12, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .opacity(status.active ? 1 : 0.35)
                .animation(Animation.linear(duration: 0.5).reduced, value: progress)
            VStack(spacing: Theme.Spacing.xs) {
                Text(clockText(status.active ? left : focusMin * 60))
                    .scaledFont(52, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                    .foregroundColor(Theme.Colors.primaryText)
                    .monospacedDigit()
                    .contentTransition(.numericText(countsDown: true))
                if status.active {
                    Text(status.label.isEmpty ? lang.s(status.isBreak ? "focus.timer.phaseBreak" : "focus.timer.phaseFocus")
                                              : status.label)
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .lineLimit(2)
                        .multilineTextAlignment(.center)
                    if status.isBreak && !status.label.isEmpty {
                        Text(lang.s("focus.timer.phaseBreak"))
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.warn)
                    }
                } else {
                    TextField(lang.s("focus.timer.label"), text: $label)
                        .focused($typing)
                        .font(Theme.Typography.headline)
                        .multilineTextAlignment(.center)
                        .submitLabel(.done)
                        .frame(maxWidth: 180, minHeight: 44)
                }
            }
            .padding(.horizontal, Theme.Spacing.lg)
        }
        .frame(width: 260, height: 260)
        .accessibilityElement(children: .contain)
    }

    private var numbersLine: String {
        String(format: lang.s("focus.line.numbers"), AppLocale.minutes(focusMin, short: true),
               AppLocale.minutes(breakMin, short: true), AppLocale.number(cycles))
    }

    private var setup: some View {
        VStack(spacing: Theme.Spacing.md) {
            Button {
                typing = false
                Haptics.play(.selection)
                editingNumbers = BubbleAsk(id: "numbers")
            } label: {
                HStack(spacing: Theme.Spacing.xs) {
                    Text(numbersLine)
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.primaryText)
                    Image(systemName: "chevron.down")
                        .scaledFont(12, weight: .semibold)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, Theme.Spacing.md)
                .frame(minHeight: 44)
                .background(Capsule().fill(Theme.Colors.surface))
            }
            .buttonStyle(PressScale())
            .accessibilityHint(lang.s("focus.numbers.hint"))

            // Only with the scenes switch on (`ScenesAccess`); off, the session has none.
            if !scenes.isEmpty {
                HStack(spacing: Theme.Spacing.sm) {
                    sceneMenu(lang.s("focus.timer.scene"), $startScene)
                    sceneMenu(lang.s("focus.timer.endScene"), $endScene)
                }
            }

            Button { Task { await start() } } label: {
                Group {
                    if busy { LoadingDots(color: Theme.Colors.onAccent) } else {
                        Label(lang.s("focus.timer.start"), systemImage: "play.fill")
                    }
                }
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.onAccent)
                .frame(maxWidth: 260, minHeight: 52)
                .background(Capsule().fill(Theme.Colors.accent))
            }
            .buttonStyle(PressScale())
            .disabled(busy)
        }
    }

    private var running: some View {
        VStack(spacing: Theme.Spacing.md) {
            Text(String(format: lang.s("focus.line.cycle"), AppLocale.number(status.cycleIdx), AppLocale.number(status.cycles)))
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.secondaryText)
                .contentTransition(.numericText())
            HStack(spacing: Theme.Spacing.sm) {
                Button { Task { await stop(cancel: false) } } label: {
                    Group {
                        if busy { LoadingDots(color: Theme.Colors.onAccent) } else {
                            Label(lang.s("focus.timer.finish"), systemImage: "checkmark")
                        }
                    }
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .background(Capsule().fill(Theme.Colors.accent))
                }
                .buttonStyle(PressScale())
                Button { Task { await stop(cancel: true) } } label: {
                    Text(lang.s("focus.timer.cancel"))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.primaryText)
                        .frame(maxWidth: .infinity, minHeight: 48)
                        .background(Capsule().fill(Theme.Colors.surface))
                }
                .buttonStyle(PressScale())
            }
            .disabled(busy)
            .frame(maxWidth: 340)
        }
    }

    private func sceneMenu(_ title: String, _ value: Binding<String>) -> some View {
        Menu {
            Picker(title, selection: value) {
                Text(lang.s("focus.timer.noScene")).tag("")
                ForEach(scenes) { sc in Text(sc.label).tag(sc.name) }
            }
        } label: {
            Text(scenes.first { $0.name == value.wrappedValue }?.label ?? title)
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .padding(.horizontal, Theme.Spacing.md)
                .frame(minHeight: 44)
                .background(Capsule().stroke(Theme.Colors.hairline))
        }
    }

    /// Seconds left in this phase, from its end.
    private var left: Int { clock.remaining(at: now) }

    private var progress: CGFloat {
        guard status.totalSec > 0 else { return 0 }
        return CGFloat(left) / CGFloat(status.totalSec)
    }

    private func clockText(_ sec: Int) -> String {
        AppLocale.number(max(0, sec) / 60, minDigits: 2) + ":" + AppLocale.number(max(0, sec) % 60, minDigits: 2)
    }

    private func refresh() async {
        do {
            let wasActive = status.active
            let next = try await state.api.getFocusStatus()
            status = next
            now = Date()
            clock.endsAt = next.active
                ? next.phaseEndsAt ?? now.addingTimeInterval(TimeInterval(next.remainingSec)) : nil
            clock.refreshed()
            // الجلسة خلصت لحالها (آخر دورة) — مش بكبسة إلغاء: هزّة نجاح.
            if wasActive && !next.active && !busy { Haptics.play(.success); ended() }
            // الجزيرة الديناميكية/شاشة القفل تتبع حالة الخادم.
            FocusLiveActivity.shared.sync(next)
        }
        catch { clock.refreshed() }
    }

    private func start() async {
        busy = true; notice = ""; typing = false
        do {
            try await state.api.startFocus(
                focusMin: focusMin, breakMin: breakMin, cycles: cycles,
                scene: startScene, endScene: endScene, label: label)
            await refresh()
        } catch {
            notice = lang.s(error.localizedDescription == "already_active"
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

/// The session's numbers in a bubble: minutes of focus, of break, and how many rounds.
private struct FocusNumbersCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Binding var focusMin: Int
    @Binding var breakMin: Int
    @Binding var cycles: Int
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(lang.s("focus.numbers.title"))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
                .accessibilityAddTraits(.isHeader)
            row("focus.numbers.focus", $focusMin, 5...120, step: 5)
            row("focus.numbers.break", $breakMin, 0...30, step: 1)
            row("focus.numbers.cycles", $cycles, 1...8, step: 1)
            Button(action: dismiss) {
                Text(lang.s("common.done"))
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(Capsule().fill(Theme.Colors.accent))
            }
            .buttonStyle(PressScale())
        }
    }

    private func row(_ key: String, _ value: Binding<Int>, _ range: ClosedRange<Int>, step: Int) -> some View {
        HStack {
            Text(lang.s(key))
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer()
            Text(AppLocale.number(value.wrappedValue))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title3)
                .foregroundColor(Theme.Colors.primaryText)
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
