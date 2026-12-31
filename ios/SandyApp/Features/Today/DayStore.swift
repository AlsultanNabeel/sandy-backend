import Combine
import SwiftUI

/// His day as Today reads it: what has a time, what can happen whenever, his habits, Sandy's word
/// and what waits for his answer. Today and «كل اليوم» draw the same one.
@MainActor
final class DayStore: ObservableObject {
    let tasks = ItemsStore(list: "tasks")
    let habits = ItemsStore(list: "habits")
    let reminders = SchedulesStore()
    let nudge = DailyNudgeStore()
    let expenses = LogStore(kind: "expense")
    let hub = HubStore()
    let devices = DevicesStore()
    /// One part by itself on another page; nil for the whole page.
    let only: String?
    private var follows: AnyCancellable?

    init(only: String? = nil) {
        self.only = only
        let changes = [tasks.objectWillChange, habits.objectWillChange, reminders.objectWillChange,
                       nudge.objectWillChange, expenses.objectWillChange, hub.objectWillChange,
                       devices.objectWillChange]
        follows = Publishers.MergeMany(changes).sink { [weak self] _ in self?.objectWillChange.send() }
    }

    /// Whether what is on screen draws from this: the whole page does from everything, a part
    /// put on another page only from its own.
    func shows(_ parts: String...) -> Bool { only.map(parts.contains) ?? true }

    var offline: Bool { tasks.offline || reminders.offline || habits.offline }

    /// Nothing of the day is known yet.
    var isFirstLoad: Bool { tasks.loading && !tasks.hasSnapshot && moments.isEmpty }

    /// The first whole read came back.
    @Published private(set) var hasLoaded = false

    /// Nothing of his is in the app: no task, habit, reminder, expense or device, and nothing waits.
    var isBlank: Bool {
        tasks.items.isEmpty && habits.items.isEmpty && reminders.items.isEmpty && expenses.entries.isEmpty
            && devices.devices.isEmpty && hub.isEmpty && !offline
    }

    func reload(_ state: AppState) async {
        let api = state.api
        let day = shows("sandy_line", "up_next", "rest_of_day", "anytime")
        let waiting = state.showsHub && shows("waiting")
        async let a: Void = day ? tasks.load(api: api) : ()
        async let b: Void = shows("sandy_line", "habits") ? habits.load(api: api) : ()
        async let c: Void = day ? reminders.load(api: api) : ()
        async let d: Void = shows("spent") ? expenses.load(api: api) : ()
        async let e: Void = only == nil ? devices.load(api: api) : ()
        // The budget alert on a new expense needs this month's numbers.
        async let f: Void = only == nil ? LifeStatsStore.shared.load(api: api) : ()
        // Once a day; a fetch that failed is tried again on the next reload.
        async let g: Void = shows("sandy_line") ? nudge.loadIfNeeded(api: api) : ()
        async let h: Void = waiting ? hub.refresh(api: api) : ()
        _ = await (a, b, c, d, e, f, g, h)
        if !Task.isCancelled { hasLoaded = true }
        // Only a real answer moves the buttons: a failed read keeps what was known.
        if only == nil, devices.notice.isEmpty {
            let robot = devices.nodes.contains { $0.capabilities.contains("audio") }
            UserDefaults.standard.set(robot, forKey: TodayView.hasRobotKey)
            UserDefaults.standard.set(!devices.homeDevices.isEmpty, forKey: TodayView.hasHomeKey)
        }
    }

    // MARK: - What has a time

    /// Every timed open task and pending reminder, by time.
    private var timed: [DayMoment] {
        let taskMoments = tasks.items.compactMap { t -> DayMoment? in
            guard let d = NotificationManager.parseISO(t.due ?? "") else { return nil }
            return DayMoment(date: d, source: .task(t))
        }
        let reminderMoments = reminders.items.compactMap { r -> DayMoment? in
            guard let d = NotificationManager.parseISO(r.fireAt) else { return nil }
            return DayMoment(date: d, source: .reminder(r))
        }
        return (taskMoments + reminderMoments).sorted { $0.date < $1.date }
    }

    private var endOfToday: Date { Calendar.current.startOfDay(for: Date()).addingTimeInterval(86_400) }

    /// Timed tasks up to the end of today (late ones included) and today's reminders.
    var moments: [DayMoment] { timed.filter { $0.date < endOfToday } }

    /// «الجاي»: the next thing still ahead today; with none, tomorrow's (or the next day's) first.
    func upNext(_ lang: LanguageManager) -> NextUp? {
        let now = Date()
        if let next = moments.first(where: { $0.date >= now }) {
            return NextUp(moment: next, later: false, lang: lang)
        }
        return timed.first { $0.date >= endOfToday }.map { NextUp(moment: $0, later: true, lang: lang) }
    }

    /// Open tasks with no time today: they can happen whenever.
    var anytime: [ListItem] { tasks.items.filter { ($0.due ?? "").isEmpty } }

    var habitsLeft: Int { habits.today.filter { habits.checkedToday[$0.id] == nil }.count }

    /// Nothing is left for today, and it was read.
    var isClear: Bool { hasLoaded && moments.isEmpty && anytime.isEmpty && habitsLeft == 0 }

    /// The top of Today: how much is left, and under it the next thing, or what is late.
    func said(_ lang: LanguageManager) -> (String, String) {
        let left = moments.count + anytime.count
        guard left > 0 else {
            if habitsLeft > 0 { return (lang.n("today.habitsLeft", habitsLeft), lang.s("today.restHabits")) }
            guard hasLoaded else { return (lang.s("today.reading"), "") }
            return (lang.s(habits.today.isEmpty ? "today.clear" : "today.allDone"), lang.s("today.rest"))
        }
        let now = Date()
        if let next = moments.first(where: { $0.date >= now }) {
            return (lang.n("today.left", left), String(format: lang.s("today.nextIs"), next.text, DayRow.time(next.date)))
        }
        let late = moments.count
        return (lang.n("today.left", left), late > 0 ? String(format: lang.s("today.brief.late"), AppLocale.number(late))
                                                      : lang.s("today.noTimes"))
    }

    var spentToday: Double {
        expenses.entries.reduce(0) { sum, e in
            guard e.isIn(LifeStatsStore.shared.stats.currency),
                  let at = NotificationManager.parseISO(e.at ?? ""), Calendar.current.isDateInToday(at) else {
                return sum
            }
            return sum + (e.amount ?? 0)
        }
    }

    /// Sandy's line: her morning word when there is one, else the day in a sentence.
    func line(_ lang: LanguageManager) -> String {
        (nudge.isVisible ? nudge.nudge?.text : nil) ?? briefing(lang)
    }

    /// The day in one sentence, from what is really there.
    private func briefing(_ lang: LanguageManager) -> String {
        let late = moments.filter { $0.date < Date() }.count
        let open = tasks.items.count
        var parts: [String] = []
        if late > 0 { parts.append(String(format: lang.s("today.brief.late"), AppLocale.number(late))) }
        if open > 0 { parts.append(lang.n("today.brief.tasks", open)) }
        if habitsLeft > 0 { parts.append(lang.n("today.brief.habits", habitsLeft)) }
        guard !parts.isEmpty else {
            // Habits were there and all of them are kept: say so. Something tomorrow: say that.
            if !habits.today.isEmpty { return lang.s("today.brief.allDone") }
            return lang.s(upNext(lang) == nil ? "today.brief.free" : "today.brief.freeToday")
        }
        return lang.s("today.brief.lead") + parts.joined(separator: lang.s("today.brief.join"))
    }

    // MARK: - Acting on it

    func done(_ source: DayMoment.Source, api: APIClient) {
        Haptics.play(.success)
        RowActionsTip().invalidate(reason: .actionPerformed)
        switch source {
        case .task(let t): withAnimation { tasks.toggle(api: api, t) }
        case .reminder(let r): withAnimation { reminders.complete(api: api, r) }
        }
    }

    func snooze(_ reminder: ScheduleItem, minutes: Int, api: APIClient) {
        withAnimation { reminders.snooze(api: api, reminder, minutes: minutes) }
    }

    func delete(_ source: DayMoment.Source, api: APIClient) {
        switch source {
        case .task(let t): withAnimation { tasks.delete(api: api, t) }
        case .reminder(let r): withAnimation { reminders.delete(api: api, r) }
        }
    }
}

/// What of the day is open on its card.
enum OpenedDay: Identifiable {
    case task(ListItem), habit(ListItem), reminder(ScheduleItem)

    var id: String {
        switch self {
        case .task(let t): return "t" + t.id
        case .habit(let h): return "h" + h.id
        case .reminder(let r): return "r" + r.id
        }
    }

    init(_ source: DayMoment.Source) {
        switch source {
        case .task(let t): self = .task(t)
        case .reminder(let r): self = .reminder(r)
        }
    }
}

extension View {
    /// The card of what he tapped of his day, to read, edit or delete.
    func dayCard(_ opened: Binding<OpenedDay?>, _ day: DayStore, api: APIClient,
                 lang: LanguageManager) -> some View {
        smallSheet(item: opened) { shown, close in
            switch shown {
            case .task(let t):
                let notes = ListItem.listsWithNotes.contains(t.list)
                BlockDetailCard(subject: .item(t, isHabit: false, hasNotes: notes), title: lang.s("today.task"),
                                save: { day.tasks.update(api: api, t, $0.itemDraft(isHabit: false, hasNotes: notes)) },
                                delete: { day.tasks.delete(api: api, t) },
                                finish: { day.done(.task(t), api: api) }, dismiss: close)
            case .habit(let h):
                BlockDetailCard(subject: .item(h, isHabit: true, hasNotes: false), title: lang.s("today.habit"),
                                save: { day.habits.update(api: api, h, $0.itemDraft(isHabit: true, hasNotes: false)) },
                                delete: { day.habits.delete(api: api, h) }, dismiss: close)
            case .reminder(let r):
                BlockDetailCard(subject: .reminder(r, allowRepeat: true), title: lang.s("blocks.reminders"),
                                save: { new in Task { _ = await day.reminders.update(api: api, r, new.reminderEdit) } },
                                delete: { day.reminders.delete(api: api, r) },
                                finish: (r.recurrence ?? "").isEmpty ? { day.done(.reminder(r), api: api) } : nil,
                                dismiss: close)
            }
        }
    }

    /// Reads the day when it opens, on the way back to it and after a change made anywhere else.
    func followsDay(_ day: DayStore, _ state: AppState) -> some View {
        task { await day.reload(state) }
            .refreshOnReturn { await day.reload(state) }
            .modifier(HubFollow(store: day.hub, on: day.shows("waiting")))
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await day.reload(state) }
            }
    }
}
