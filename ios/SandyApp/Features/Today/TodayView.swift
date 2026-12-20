import SwiftUI

/// اليوم — Sandy's page for him, read top to bottom: the greeting on one line and one line from
/// her; «بانتظارك», what she did and what waits for his answer (the hub, answered in place);
/// «الجاي» big, the next timed thing (tomorrow's first when today has none left); the rest of
/// today, what can happen any time, habits as rings; then Focus, Home and the robot by name.
/// The ask bar sits at the bottom by the thumb, over the tabs.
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
    @StateObject private var devices = DevicesStore()
    @StateObject private var layout = ScreenLayoutStore(screen: "today")
    @State private var showProfile = false
    @State private var arranging = false
    @State private var openDevice: DeviceItem?
    @State private var editingDevice: DeviceItem?
    /// A robot is linked (a board that speaks): its button shows next to the home one.
    @AppStorage("today.hasRobot") private var hasRobot = false
    /// Devices of his home are there: the home button shows.
    @AppStorage("today.hasHome") private var hasHome = false
    @State private var editingTask: ListItem?
    @State private var editingHabit: ListItem?
    @State private var editingReminder: ScheduleItem?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                header
                // In his order (`ScreenLayoutStore`): the page's own parts, the features and the
                // devices he put on it; «رتّب الصفحة» at the bottom changes it, and so does Sandy.
                ForEach(LayoutBlock.of(layout.shown(state))) { block in
                    blockView(block)
                }
                arrangeButton
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.bottom, Theme.Spacing.xl)
        }
        // The ask bar by the thumb: over the tabs, under everything it changes.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            AskBar { await reload() }
                .padding(.horizontal, Theme.Spacing.md)
                .padding(.bottom, Theme.Spacing.sm)
                .padding(.top, Theme.Spacing.xs)
                .background(Theme.Colors.background.ignoresSafeArea(edges: [.horizontal, .bottom]))
        }
        .scrollDismissesKeyboard(.interactively)
        .toolbar(.hidden, for: .navigationBar)
        .task { await reload() }
        .task { await weather.load(api: state.api) }
        .modifier(HubFollow(store: hub))
        .pullToRefresh { await reload() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await reload() }
        }
        .sheet(isPresented: $showProfile) { NavigationStack { ProfileView() } }
        .sheet(isPresented: $arranging) {
            LayoutEditor(store: layout, devices: devices.devices)
                .environmentObject(state)
                .environmentObject(lang)
        }
        .sheet(item: $openDevice) { device in
            DeviceDetailSheet(name: device.name, store: devices, edit: { editingDevice = $0 })
                .environmentObject(state)
                .environmentObject(lang)
        }
        .sheet(item: $editingDevice) { device in
            DeviceSheet(nodes: devices.nodes, existing: device) { draft in
                try await devices.update(api: state.api, device: device, draft: draft)
            }
            .environmentObject(state)
            .environmentObject(lang)
        }
        .task { await layout.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyLayoutChanged)) { _ in
            Task { await layout.load(api: state.api) }
        }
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
        async let g: Void = devices.load(api: state.api)
        // The budget alert on a new expense needs this month's numbers.
        async let e: Void = LifeStatsStore.shared.load(api: state.api)
        // Once a day; a fetch that failed is tried again on the next reload.
        async let f: Void = nudge.loadIfNeeded(api: state.api)
        async let h: Void = refreshHub()
        _ = await (a, b, c, d, e, f, g, h)
        // Only a real answer moves the buttons: a failed or demo read keeps what was known.
        if devices.notice.isEmpty, !devices.demo {
            hasRobot = devices.nodes.contains { $0.capabilities.contains("audio") }
            hasHome = !devices.homeDevices.isEmpty
        }
    }

    private func refreshHub() async {
        if state.showsHub { await hub.refresh(api: state.api) }
    }

    private func done(_ source: RibbonMoment.Source) {
        Haptics.play(.success)
        switch source {
        case .task(let t): withAnimation { tasks.toggle(api: state.api, t) }
        case .reminder(let r): withAnimation { reminders.complete(api: state.api, r) }
        }
    }

    private func open(_ source: RibbonMoment.Source) {
        switch source {
        case .task(let t): editingTask = t
        case .reminder(let r): editingReminder = r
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

    /// Every timed open task and pending reminder, by time.
    private var timed: [RibbonMoment] {
        let taskMoments = tasks.items.compactMap { t -> RibbonMoment? in
            guard let d = NotificationManager.parseISO(t.due ?? "") else { return nil }
            return RibbonMoment(id: "t" + t.id, date: d, text: t.text, source: .task(t))
        }
        let reminderMoments = reminders.items.compactMap { r -> RibbonMoment? in
            guard let d = NotificationManager.parseISO(r.fireAt) else { return nil }
            return RibbonMoment(id: "r" + r.id, date: d, text: r.text, source: .reminder(r))
        }
        return (taskMoments + reminderMoments).sorted { $0.date < $1.date }
    }

    private var endOfToday: Date { Calendar.current.startOfDay(for: Date()).addingTimeInterval(86_400) }

    /// Timed tasks up to the end of today (late ones included) and today's reminders.
    private var moments: [RibbonMoment] { timed.filter { $0.date < endOfToday } }

    /// «الجاي»: the next thing still ahead today; with none, tomorrow's (or the next day's) first.
    private var upNext: (moment: RibbonMoment, tomorrow: Bool)? {
        let now = Date()
        if let next = moments.first(where: { $0.date >= now }) { return (next, false) }
        guard let later = timed.first(where: { $0.date >= endOfToday }) else { return nil }
        return (later, true)
    }

    /// The rest of today under «الجاي»: what is late and what comes after it.
    private var restOfDay: [RibbonMoment] {
        guard let next = upNext, !next.tomorrow else { return moments }
        return moments.filter { $0.id != next.moment.id }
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
        if left > 0 { parts.append(String(format: lang.s("today.brief.habits"), AppLocale.number(left))) }
        guard !parts.isEmpty else {
            // Habits were there and all of them are kept: say so. Something tomorrow: say that.
            if !habits.today.isEmpty { return lang.s("today.brief.allDone") }
            return lang.s(upNext == nil ? "today.brief.free" : "today.brief.freeToday")
        }
        return lang.s("today.brief.lead") + parts.joined(separator: lang.s("today.brief.join"))
    }

    // MARK: - His order

    @ViewBuilder
    private func blockView(_ block: LayoutBlock) -> some View {
        switch block {
        case .section(let key): sectionView(key)
        case .features(let keys): FeatureShortcuts(features: keys)
        case .devices(let names):
            DeviceTileRows(devices: names.compactMap { n in devices.devices.first { $0.name == n } },
                           store: devices, open: { openDevice = $0 }, edit: { editingDevice = $0 })
        }
    }

    /// The page's own parts, by the keys the server knows (`screen_layout.SECTIONS["today"]`).
    @ViewBuilder
    private func sectionView(_ key: String) -> some View {
        switch key {
        case "sandy_line": sandyLine
        case "waiting": if state.showsHub { WaitingSection(store: hub) }
        case "up_next": upNextCard
        case "rest_of_day": restOfDaySection
        case "anytime": anytimeSection
        case "habits": habitsSection
        case "places": places
        case "spent": footer
        default: EmptyView()
        }
    }

    @ViewBuilder
    private var upNextCard: some View {
        if let next = upNext {
            UpNextCard(moment: next.moment, tomorrow: next.tomorrow,
                       onOpen: { open(next.moment.source) },
                       onDone: { done(next.moment.source) })
        }
    }

    @ViewBuilder
    private var restOfDaySection: some View {
        if !moments.isEmpty || !anytime.isEmpty { OneTimeTip(tip: RowActionsTip()) }
        if tasks.loading && !tasks.hasSnapshot && moments.isEmpty {
            SkeletonList(rows: 3)
        } else if !restOfDay.isEmpty {
            section("today.restOfDay") {
                DayRibbon(moments: restOfDay,
                          onDone: done,
                          onOpen: open,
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
    }

    @ViewBuilder
    private var anytimeSection: some View {
        if !anytime.isEmpty {
            section("today.anytime") {
                VStack(spacing: Theme.Spacing.sm) {
                    ForEach(anytime) { item in anytimeRow(item) }
                }
            }
        }
    }

    @ViewBuilder
    private var habitsSection: some View {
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
    }

    /// «رتّب الصفحة»: what is on this page and in which order is his.
    private var arrangeButton: some View {
        Button { arranging = true } label: {
            Label(lang.s("layout.edit"), systemImage: "slider.horizontal.3")
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.plain)
        .padding(.top, Theme.Spacing.sm)
    }

    // MARK: - Pieces

    /// The greeting on one line with the date and weather under it, and his initial that opens
    /// Profile.
    private var header: some View {
        HStack(alignment: .center, spacing: Theme.Spacing.md) {
            VStack(alignment: .leading, spacing: 2) {
                Text(greeting)
                    .scaledFont(26, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                    .foregroundColor(Theme.Colors.primaryText)
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
                Text(dateLine)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            Button { showProfile = true } label: { initial }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("today.profile"))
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

    private var name: String {
        let n = state.onboarding.preferredName.isEmpty ? state.onboarding.name : state.onboarding.preferredName
        return n.trimmingCharacters(in: .whitespaces)
    }

    /// His first letter in a circle: the way to his profile.
    private var initial: some View {
        Group {
            if let first = name.first {
                Text(String(first).uppercased())
                    .scaledFont(18, weight: .bold, design: .rounded)
            } else {
                Image(systemName: "person.fill").scaledFont(17, weight: .semibold)
            }
        }
        .foregroundColor(Theme.Colors.primaryText)
        .frame(width: 44, height: 44)
        .background(Circle().fill(Theme.Colors.surface))
    }

    /// One line from Sandy: her morning word when there is one (its question answered right
    /// here), else the day in a sentence.
    private var sandyLine: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                SandyAvatar(size: 30, mood: .happy)
                Text(nudge.isVisible ? (nudge.nudge?.text ?? briefing) : briefing)
                    .scaledFont(18, weight: .medium, design: .rounded, relativeTo: .title3)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
                    .padding(.top, 3)
            }
            .accessibilityElement(children: .combine)
            if nudge.isVisible, nudge.nudge?.isQuestion == true {
                NudgeAnswerField(store: nudge).padding(.leading, 30 + Theme.Spacing.sm)
            }
        }
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: nudge.isVisible)
    }

    /// Focus, Home and the robot, each by its name; Home and the robot only when they are there.
    private var places: some View {
        HStack(spacing: Theme.Spacing.sm) {
            place("today.focus", "target") { FocusView() }
            if hasHome { place("today.home", "house") { ControlView() } }
            if hasRobot { place("today.robot", "face.smiling") { RobotView() } }
        }
        .padding(.top, Theme.Spacing.xs)
    }

    private func place<D: View>(_ key: String, _ icon: String,
                                @ViewBuilder destination: @escaping () -> D) -> some View {
        NavigationLink { destination() } label: {
            VStack(spacing: 6) {
                Image(systemName: icon)
                    .scaledFont(18, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                Text(lang.s(key))
                    .scaledFont(14, weight: .semibold, design: .rounded)
                    .foregroundColor(Theme.Colors.primaryText)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, minHeight: 64)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
        }
        .buttonStyle(PressScale())
    }

    private var greeting: String {
        let h = Calendar.current.component(.hour, from: Date())
        let base = lang.s(h < 12 && h >= 5 ? "today.hello.morning"
                          : h < 18 && h >= 12 ? "today.hello.afternoon" : "today.hello.evening")
        return name.isEmpty ? base : base + " " + name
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
