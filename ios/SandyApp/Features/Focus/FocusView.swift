import SwiftUI

/// تبويب الفوكس — مؤقّت بومودورو + إحصائيات. المؤقّت بيربط جلسته بمشهد بداية/نهاية
/// من المشاهد، فبيقرأ القائمة من نفس `RobotStore` (للقراءة فقط)؛ إدارة المشاهد
/// نفسها صارت بتبويب الروبوت. يطابق studio.focus.* بالويب.
struct FocusView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    enum Sub: String, CaseIterable { case timer, stats }
    @State private var sub: Sub = .timer

    /// قائمة المشاهد لقوائم البداية/النهاية بالمؤقّت — قراءة فقط من نفس ستور الروبوت.
    @StateObject private var robot = RobotStore()

    var body: some View {
        // الخلفية موحّدة على مستوى MainTabView — لا نكرّرها هون (طبقة مهدورة).
        ZStack {
            VStack(spacing: 0) {
                subPicker
                ScrollView {
                    VStack(spacing: Theme.Spacing.md) {
                        switch sub {
                        case .timer:  TimerSection(scenes: state.showsScenes ? robot.scenes : [])
                        case .stats:  StatsSection()
                        }
                    }
                    .padding(Theme.Spacing.md)
                    .padding(.bottom, Theme.Spacing.xxl + Theme.Spacing.xl)
                }
                .pullToRefresh { if state.showsScenes { await robot.load(api: state.api) } }
            }
        }
        .navigationTitle(lang.s("tabs.focus"))
        .task(id: state.showsScenes) { if state.showsScenes { await robot.load(api: state.api) } }
    }

    private var subPicker: some View {
        Picker("", selection: $sub) {
            Text(lang.s("focus.sub.timer")).tag(Sub.timer)
            Text(lang.s("focus.sub.stats")).tag(Sub.stats)
        }
        .pickerStyle(.segmented)
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.top, Theme.Spacing.sm)
    }
}

// MARK: - المؤقّت (بومودورو)

private struct TimerSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    let scenes: [DeviceScene]
    @Environment(\.scenePhase) private var scenePhase

    @State private var status = FocusStatus()
    @State private var clock = FocusClock()
    @State private var now = Date()
    @State private var loaded = false
    @State private var notice = ""

    // إعدادات جلسة جديدة
    @State private var label = ""
    @State private var focusMin = "25"
    @State private var breakMin = "5"
    @State private var cycles = "4"
    @State private var startScene = ""
    @State private var endScene = ""
    @State private var busy = false

    private let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            if !notice.isEmpty {
                SandyNotice(notice, kind: .gentleWarning)
            }
            if status.active {
                runningCard
            } else {
                setupCard
            }
        }
        .onReceive(tick) { _ in
            now = Date()
            // The phase ended: the server says what comes next.
            if status.active && clock.shouldRefresh(at: now) { Task { await refresh() } }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await refresh() } }
        }
        .task {
            await refresh()
            loaded = true
        }
        // «إنهاء» من الجزيرة الديناميكية أو شاشة القفل — زامن الشاشة.
        .onReceive(FocusLiveActivity.shared.changed) { _ in
            Task { await refresh() }
        }
    }

    // ── جلسة شغّالة: حلقة عدّ تنازلي + الطور + الدورة + أزرار الإنهاء ──────
    private var runningCard: some View {
        VStack(spacing: Theme.Spacing.md) {
                ZStack {
                    Circle()
                        .stroke(Theme.Colors.border, lineWidth: 10)
                    Circle()
                        .trim(from: 0, to: progress)
                        .stroke(
                            LinearGradient(colors: [Theme.Colors.accent, Theme.Colors.accentDeep],
                                           startPoint: .top, endPoint: .bottom),
                            style: StrokeStyle(lineWidth: 10, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                        .animation(Animation.linear(duration: 0.5).reduced, value: progress)
                    VStack(spacing: Theme.Spacing.xs) {
                        Text(clockText(left))
                            .scaledFont(40, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                            .foregroundColor(Theme.Colors.primaryText)
                            .monospacedDigit()
                        Text(status.isBreak ? lang.s("focus.timer.phaseBreak")
                                             : lang.s("focus.timer.phaseFocus"))
                            .font(Theme.Typography.callout)
                            .foregroundColor(status.isBreak ? Theme.Colors.warn : Theme.Colors.accent)
                    }
                }
                .frame(width: 200, height: 200)

                if !status.label.isEmpty {
                    Text(status.label)
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.primaryText)
                }
                Text("\(lang.s("focus.timer.cycle")) \(AppLocale.number(status.cycleIdx))/\(AppLocale.number(status.cycles))")
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)

                HStack(spacing: Theme.Spacing.md) {
                    SandyButton(title: lang.s("focus.timer.finish"),
                                systemImage: "checkmark", isLoading: busy) {
                        Task { await stop(cancel: false) }
                    }
                    SandyButton(title: lang.s("focus.timer.cancel"),
                                systemImage: "xmark", style: .secondary) {
                        Task { await stop(cancel: true) }
                    }
                }
        }
        .frame(maxWidth: .infinity)
        .sandyCard(.primary)
    }

    // ── إعداد جلسة جديدة ─────────────────────────────────────────────────
    private var setupCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                TextField(lang.s("focus.timer.labelPlaceholder"), text: $label)
                    .textFieldStyle(.plain)
                    .padding(Theme.Spacing.sm)
                    .background(RoundedRectangle(cornerRadius: Theme.Radius.control)
                        .fill(.ultraThinMaterial))

                HStack(spacing: Theme.Spacing.sm) {
                    numField(lang.s("focus.timer.focusMin"), $focusMin)
                    numField(lang.s("focus.timer.breakMin"), $breakMin)
                    numField(lang.s("focus.timer.cycles"), $cycles)
                }

                // Only with the scenes switch on (`ScenesAccess`); off, the session has none.
                if !scenes.isEmpty {
                    sceneMenu(lang.s("focus.timer.scene"), $startScene)
                    sceneMenu(lang.s("focus.timer.endScene"), $endScene)
                }

                SandyButton(title: lang.s("focus.timer.start"),
                            systemImage: "play.fill", isLoading: busy, fillWidth: true) {
                    Task { await start() }
                }
            }
        }
    }

    private func numField(_ title: String, _ value: Binding<String>) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(title)
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            TextField("0", text: value)
                .keyboardType(.numberPad)
                .multilineTextAlignment(.center)
                .padding(Theme.Spacing.sm)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.control)
                    .fill(.ultraThinMaterial))
        }
    }

    private func sceneMenu(_ title: String, _ value: Binding<String>) -> some View {
        HStack {
            Text(title)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.secondaryText)
            Spacer()
            Picker(title, selection: value) {
                Text(lang.s("focus.timer.noScene")).tag("")
                ForEach(scenes) { sc in
                    Text("\(sc.icon) \(sc.label)").tag(sc.name)
                }
            }
            .pickerStyle(.menu)
            .tint(Theme.Colors.accent)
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
            if wasActive && !next.active && !busy { Haptics.play(.success) }
            // الجزيرة الديناميكية/شاشة القفل تتبع حالة الخادم.
            FocusLiveActivity.shared.sync(next)
        }
        catch { clock.refreshed() }
    }

    private func start() async {
        busy = true; notice = ""
        do {
            try await state.api.startFocus(
                focusMin: Digits.integer(focusMin) ?? 25,
                breakMin: Digits.integer(breakMin) ?? 0,
                cycles: Digits.integer(cycles) ?? 1,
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
        } catch {
            notice = lang.s("focus.timer.stopError")
        }
        busy = false
    }
}

// MARK: - إحصائيات (تاريخ الجلسات)

private struct StatsSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var history: [FocusSession] = []
    @State private var loaded = false

    /// The rows listed; the week above is worked out from everything fetched.
    private static let listed = 30

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if !history.isEmpty {
                FocusWeekSummary(week: FocusWeek.make(history))
                    .padding(.bottom, Theme.Spacing.sm)
            }
            Text(lang.s("focus.stats.historyTitle"))
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)

            if loaded && history.isEmpty {
                Text(lang.s("focus.stats.noHistory"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            ForEach(history.prefix(Self.listed)) { h in
                SandyCard {
                    HStack(spacing: Theme.Spacing.md) {
                        Image(systemName: h.completed ? "checkmark.circle.fill" : "stop.circle")
                            .foregroundColor(h.completed ? Theme.Colors.success : Theme.Colors.secondaryText)
                        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                            Text(h.label.isEmpty ? lang.s("focus.timer.phaseFocus") : h.label)
                                .font(Theme.Typography.body)
                                .foregroundColor(Theme.Colors.primaryText)
                            if !h.completed {
                                Text(lang.s("focus.stats.cancelled"))
                                    .font(Theme.Typography.caption)
                                    .foregroundColor(Theme.Colors.secondaryText)
                            }
                        }
                        Spacer(minLength: 0)
                        Text("\(AppLocale.number(h.minutes)) \(lang.s("focus.stats.min"))")
                            .font(Theme.Typography.headline)
                            .foregroundColor(Theme.Colors.accent)
                            .monospacedDigit()
                    }
                }
            }
        }
        .task {
            // The server's most (200), so a busy week is counted whole.
            history = (try? await state.api.getFocusHistory(limit: 200)) ?? []
            loaded = true
        }
    }
}
