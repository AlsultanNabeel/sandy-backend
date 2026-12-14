import SwiftUI

/// اليوم — one screen that says what today holds and lets you act on it in place:
/// a sentence about your day, the ask bar, the rest of the day as a ribbon, what can
/// happen any time, and today's habits as rings. Nothing here needs another screen.
struct TodayView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @StateObject private var tasks = ItemsStore(list: "tasks")
    @StateObject private var habits = ItemsStore(list: "habits")
    @StateObject private var reminders = SchedulesStore()
    @StateObject private var nudge = DailyNudgeStore()
    @StateObject private var weather = WeatherStore()
    @StateObject private var expenses = LogStore(kind: "expense")
    @StateObject private var hub = HubStore()
    @State private var showProfile = false
    /// A robot is linked (a board that speaks): its button shows next to the home one.
    @AppStorage("today.hasRobot") private var hasRobot = false
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var editingTask: ListItem?
    @State private var editingHabit: ListItem?
    @State private var editingReminder: ScheduleItem?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                header
                Text(briefing)
                    .scaledFont(20, weight: .semibold, design: .rounded, relativeTo: .title2)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
                AskBar { await reload() }
                if nudge.nudge != nil && !nudge.dismissed { DailyNudgeCard(store: nudge) }
                if !moments.isEmpty || !anytime.isEmpty { OneTimeTip(tip: RowActionsTip()) }
                section("today.restOfDay") {
                    if tasks.loading && !tasks.hasSnapshot && moments.isEmpty {
                        SkeletonList(rows: 3)
                    } else {
                    DayRibbon(moments: moments,
                              onDone: { source in
                                  switch source {
                                  case .task(let t): withAnimation { tasks.toggle(api: state.api, t) }
                                  case .reminder(let r): withAnimation { reminders.complete(api: state.api, r) }
                                  }
                              },
                              onOpen: { source in
                                  switch source {
                                  case .task(let t): editingTask = t
                                  case .reminder(let r): editingReminder = r
                                  }
                              },
                              onSnooze: { r, minutes in
                                  withAnimation { reminders.snooze(api: state.api, r, minutes: minutes) }
                              },
                              onDelete: { source in
                                  switch source {
                                  case .task(let t): withAnimation { tasks.delete(api: state.api, t) }
                                  case .reminder(let r): withAnimation { reminders.delete(api: state.api, r) }
                                  }
                              })
                    }
                }
                if !anytime.isEmpty {
                    section("today.anytime") {
                        VStack(spacing: Theme.Spacing.sm) {
                            ForEach(anytime) { item in anytimeRow(item) }
                        }
                    }
                }
                if !habits.today.isEmpty {
                    section("today.habits", trailing: habitCount) {
                        HabitProgressLine(habits: habits)
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: Theme.Spacing.md) {
                                ForEach(habits.today) { h in
                                    HabitRing(title: h.text, checked: habits.checkedToday[h.id] != nil) {
                                        habits.toggle(api: state.api, h)
                                    }
                                    .contextMenu {
                                        Button { editingHabit = h } label: {
                                            Label(lang.s("blocks.edit"), systemImage: "pencil")
                                        }
                                        Button(role: .destructive) { habits.delete(api: state.api, h) } label: {
                                            Label(lang.s("blocks.delete"), systemImage: "trash")
                                        }
                                    }
                                    .accessibilityAction(named: lang.s("a11y.edit")) { editingHabit = h }
                                    .accessibilityAction(named: lang.s("a11y.delete")) {
                                        habits.delete(api: state.api, h)
                                    }
                                }
                            }
                            .animation(Animation.spring(response: 0.5, dampingFraction: 0.8).reduced,
                                       value: habits.today.map(\.id))
                        }
                    }
                }
                footer
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.bottom, 120)
        }
        .scrollDismissesKeyboard(.interactively)
        .toolbar(.hidden, for: .navigationBar)
        .task { await reload() }
        .task { await weather.load(api: state.api) }
        .pullToRefresh { await reload() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await reload() }
        }
        .sheet(isPresented: $showProfile) { NavigationStack { ProfileView() } }
        .bubble(item: $editingTask) { t, close in
            let notes = ListItem.listsWithNotes.contains(t.list)
            BlockDetailCard(subject: .item(t, isHabit: false, hasNotes: notes), title: lang.s("today.task"),
                            save: { tasks.update(api: state.api, t, $0.itemDraft(isHabit: false, hasNotes: notes)) },
                            delete: { tasks.delete(api: state.api, t) }, dismiss: close)
        }
        .bubble(item: $editingHabit) { h, close in
            BlockDetailCard(subject: .item(h, isHabit: true, hasNotes: false), title: lang.s("today.habit"),
                            save: { habits.update(api: state.api, h, $0.itemDraft(isHabit: true, hasNotes: false)) },
                            delete: { habits.delete(api: state.api, h) }, dismiss: close)
        }
        .bubble(item: $editingReminder) { r, close in
            BlockDetailCard(subject: .reminder(r, allowRepeat: true), title: lang.s("blocks.reminders"),
                            save: { new in
                                Task { _ = await reminders.update(api: state.api, r, text: new.trimmed,
                                                                 at: new.time ?? Date(),
                                                                 recurrence: new.repeatRule.isEmpty ? nil : new.repeatRule,
                                                                 alarm: new.alarm) }
                            },
                            delete: { reminders.delete(api: state.api, r) }, dismiss: close)
        }
    }

    private var habitCount: String {
        let kept = habits.today.filter { habits.checkedToday[$0.id] != nil }.count
        return AppLocale.number(kept) + "/" + AppLocale.number(habits.today.count)
    }

    // MARK: - Data

    private func reload() async {
        async let a: Void = tasks.load(api: state.api)
        async let b: Void = habits.load(api: state.api)
        async let c: Void = reminders.load(api: state.api)
        async let d: Void = expenses.load(api: state.api)
        async let robot = state.api.getNodes()
        // The budget alert on a new expense needs this month's numbers.
        async let e: Void = LifeStatsStore.shared.load(api: state.api)
        // Once a day; a fetch that failed is tried again on the next reload.
        async let f: Void = nudge.loadIfNeeded(api: state.api)
        _ = await (a, b, c, d, e, f)
        if let nodes = try? await robot, !nodes.demo {
            hasRobot = nodes.items.contains { $0.capabilities.contains("audio") }
        }
    }

    private var spentToday: Double {
        expenses.entries.reduce(0) { sum, e in
            guard let at = NotificationManager.parseISO(e.at ?? ""), Calendar.current.isDateInToday(at) else {
                return sum
            }
            return sum + (e.amount ?? 0)
        }
    }

    /// Timed tasks up to the end of today (late ones included) and today's reminders.
    private var moments: [RibbonMoment] {
        let cal = Calendar.current
        let endOfDay = cal.startOfDay(for: Date()).addingTimeInterval(86_400)
        let taskMoments = tasks.items.compactMap { t -> RibbonMoment? in
            guard let d = NotificationManager.parseISO(t.due ?? ""), d < endOfDay else { return nil }
            return RibbonMoment(id: "t" + t.id, date: d, text: t.text, source: .task(t))
        }
        let reminderMoments = reminders.items.compactMap { r -> RibbonMoment? in
            guard let d = NotificationManager.parseISO(r.fireAt), d < endOfDay else { return nil }
            return RibbonMoment(id: "r" + r.id, date: d, text: r.text, source: .reminder(r))
        }
        return (taskMoments + reminderMoments).sorted { $0.date < $1.date }
    }

    /// Open tasks with no time today: they can happen whenever.
    private var anytime: [ListItem] {
        let timed = Set(moments.map(\.id))
        return tasks.items.filter { !timed.contains("t" + $0.id) && ($0.due ?? "").isEmpty }
    }

    /// The day in one sentence, from what is really there.
    private var briefing: String {
        let late = moments.filter { $0.date < Date() }.count
        let left = habits.today.filter { habits.checkedToday[$0.id] == nil }.count
        let open = tasks.items.count
        var parts: [String] = []
        if late > 0 { parts.append(String(format: lang.s("today.brief.late"), AppLocale.number(late))) }
        if open > 0 { parts.append(String(format: lang.s("today.brief.tasks"), AppLocale.number(open))) }
        if let next = moments.first(where: { $0.date >= Date() }) {
            let t = next.date.formatted(Date.FormatStyle(date: .omitted, time: .shortened)
                .locale(AppLocale.current))
            parts.append(String(format: lang.s("today.brief.next"), t))
        }
        if left > 0 { parts.append(String(format: lang.s("today.brief.habits"), AppLocale.number(left))) }
        guard !parts.isEmpty else {
            // Habits were there and all of them are kept: say so.
            return lang.s(habits.today.isEmpty ? "today.brief.free" : "today.brief.allDone")
        }
        return lang.s("today.brief.lead") + parts.joined(separator: lang.s("today.brief.join"))
    }

    // MARK: - Pieces

    /// Greeting, date and weather on one side; on the other, small round buttons: the hub's
    /// bell, focus, home, the robot when one is linked, and the avatar that opens Profile.
    /// At the largest text sizes the buttons go above the greeting.
    private var header: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Theme.Spacing.sm))
            : AnyLayout(HStackLayout(alignment: .top))
        return layout {
            if typeSize.isAccessibilitySize { buttons }
            VStack(alignment: .leading, spacing: 2) {
                Text(greeting)
                    .scaledFont(28, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                Text(dateLine)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            if !typeSize.isAccessibilitySize {
                Spacer(minLength: Theme.Spacing.sm)
                buttons
            }
        }
        .padding(.top, Theme.Spacing.sm)
    }

    /// «الأحد 13 ديسمبر · 18°», the weather plain information like the lock screen's.
    private var dateLine: String {
        let date = Date().formatted(Date.FormatStyle().weekday(.wide).day().month(.wide)
            .locale(AppLocale.current))
        guard let w = weather.snapshot else { return date }
        return w.tempC.isEmpty ? date : date + " · " + w.tempC + "°"
    }

    private var buttons: some View {
        HStack(spacing: Theme.Spacing.sm) {
            if state.showsHub { round { HubBell(store: hub) } }
            // Focus drives the lock-screen Live Activity.
            NavigationLink { FocusView() } label: { round { Image(systemName: "target") } }
                .accessibilityLabel(lang.s("today.focus"))
            NavigationLink { ControlView() } label: { round { Image(systemName: "house") } }
                .accessibilityLabel(lang.s("tips.home"))
            if hasRobot {
                NavigationLink { RobotView() } label: { round { Image(systemName: "face.smiling") } }
                    .accessibilityLabel(lang.s("tips.robot"))
            }
            Button { showProfile = true } label: { SandyAvatar(size: 40, mood: .happy) }
                .accessibilityLabel(lang.s("today.profile"))
        }
        .buttonStyle(.plain)
    }

    /// A round icon button, 44 points to touch.
    private func round<Label: View>(@ViewBuilder _ label: () -> Label) -> some View {
        label()
            .scaledFont(17, weight: .semibold)
            .foregroundColor(Theme.Colors.secondaryText)
            .frame(width: 44, height: 44)
            .background(Circle().fill(Theme.Colors.card))
            .overlay(Circle().stroke(Theme.Colors.hairline, lineWidth: 1))
    }

    private var greeting: String {
        let name = state.onboarding.preferredName.isEmpty ? state.onboarding.name
                                                           : state.onboarding.preferredName
        let h = Calendar.current.component(.hour, from: Date())
        let base = lang.s(h < 12 && h >= 5 ? "today.hello.morning"
                          : h < 18 && h >= 12 ? "today.hello.afternoon" : "today.hello.evening")
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        return trimmed.isEmpty ? base : base + " " + trimmed
    }

    private func section<C: View>(_ key: String, trailing: String? = nil,
                                  @ViewBuilder content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack {
                Text(lang.s(key))
                Spacer()
                if let trailing { Text(trailing).contentTransition(.numericText()) }
            }
            .scaledFont(13, weight: .semibold, design: .rounded)
            .foregroundColor(Theme.Colors.tertiaryText)
            .textCase(.uppercase)
            .accessibilityAddTraits(.isHeader)
            content()
        }
    }

    private func anytimeRow(_ item: ListItem) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Button { withAnimation { tasks.toggle(api: state.api, item) } } label: {
                Image(systemName: "circle")
                    .scaledFont(Theme.Icon.md)
                    .foregroundColor(Theme.Kinds.doing)
                    .frame(minWidth: 44, minHeight: 44)
            }
            .buttonStyle(.plain)
            Text(item.text)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer(minLength: 0)
            if item.priority == "high" {
                Image(systemName: "flag.fill").foregroundColor(Theme.Colors.warn)
            }
        }
        .padding(.vertical, 2)
        .padding(.horizontal, Theme.Spacing.sm)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.control).fill(Theme.Colors.card))
        .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.control))
        .onTapGesture { editingTask = item }
        .contextMenu {
            Button { editingTask = item } label: { Label(lang.s("blocks.edit"), systemImage: "pencil") }
            Button(role: .destructive) { tasks.delete(api: state.api, item) } label: {
                Label(lang.s("blocks.delete"), systemImage: "trash")
            }
        }
        .rowAccessibility(label: A11yText.item(item),
                          value: lang.s("a11y.notDone"), hint: lang.s("a11y.rowHint"),
                          open: { editingTask = item },
                          actions: [(lang.s("a11y.markDone"), { tasks.toggle(api: state.api, item) }),
                                    (lang.s("a11y.delete"), { tasks.delete(api: state.api, item) })])
    }

    /// Today's spending, quietly at the bottom.
    @ViewBuilder
    private var footer: some View {
        if spentToday > 0 {
            NavigationLink { LogView(kind: "expense") } label: {
                HStack {
                    Label(String(format: lang.s("today.spent"), AppLocale.number(spentToday)),
                          systemImage: "creditcard")
                    Image(systemName: "chevron.forward").font(.caption)
                }
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
            }
            .buttonStyle(.plain)
            .padding(.top, Theme.Spacing.sm)
        }
    }
}
