import Combine
import SwiftUI

// MARK: - Lists

/// One list (tasks, shopping, goals...), its open rows or its done ones.
@MainActor
final class ItemsStore: LoadableStore {
    private static let live = LiveStores<ItemsStore>()

    let list: String
    let done: Bool
    @Published var items: [ListItem] = [] { didSet { noteEdit(); saveItems() } }
    /// Habits only: the ones checked in today (a habit is never "done", it is done today).
    @Published var checkedToday: [String: String] = [:] { didSet { noteEdit(); saveChecks() } }  // habit → entry id
    private var userId: String?
    private var restored = false
    private var loadTask: Task<Void, Never>?
    /// Habits: the day `checkedToday` is for. A new day starts with nothing checked.
    var checksDay = dayFormat.string(from: Date())
    private var api: APIClient?
    private var dayWatch: AnyCancellable?

    init(list: String, done: Bool = false) {
        self.list = list
        self.done = done
        super.init()
        Self.live.add(self)
        guard isHabits else { return }
        // Past midnight, or back in front on another day: yesterday's ticks are not today's.
        dayWatch = NotificationCenter.default.publisher(for: .NSCalendarDayChanged)
            .merge(with: NotificationCenter.default.publisher(for: UIApplication.willEnterForegroundNotification))
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in MainActor.assumeIsolated { self?.startNewDayIfNeeded() } }
    }

    var isHabits: Bool { list == "habits" }

    /// A task done away from the screens (the widget's ✓): off every open tasks copy, so its
    /// notification goes with the next publish, or at once with no list open.
    static func doneElsewhere(_ id: String, userId: String?) {
        let stores = live.all.filter { $0.list == "tasks" && !$0.done && $0.restored }
        editCopies(stores, rows: \.items, key: key("tasks", false), userId: userId) { rows in
            rows.removeAll { $0.id == id }
        }
        if stores.isEmpty { NotificationManager.shared.forget(prefix: "task.", id: id) }
    }

    /// Signed out: every list's load still on its way is cancelled.
    static func cancelLoads() {
        for store in live.all { store.loadTask?.cancel() }
    }

    /// Habits: what is left today first, what is kept today sinks to the end.
    var ordered: [ListItem] {
        guard isHabits else { return items }
        let kept = items.filter { !$0.isArchived }
        return kept.filter { checkedToday[$0.id] == nil } + kept.filter { checkedToday[$0.id] != nil }
    }

    /// Habits he put away.
    var archived: [ListItem] { isHabits ? items.filter(\.isArchived) : [] }

    private static func key(_ list: String, _ done: Bool) -> String {
        "items.\(list).\(done ? "done" : "open")"
    }

    private struct Checks: Codable {
        let day: String
        let checked: [String: String]
    }

    /// The last copy from disk, once; a new day starts with nothing checked.
    private func restore(_ api: APIClient) {
        self.api = api
        guard !restored else { return }
        userId = api.currentUserId
        if let cached = DiskCache.load([ListItem].self, key: Self.key(list, done), userId: userId) {
            items = cached
            hasSnapshot = true
        }
        if isHabits, let c = DiskCache.load(Checks.self, key: "habits.checks", userId: userId),
           c.day == dayFormat.string(from: Date()) {
            checksDay = c.day
            checkedToday = c.checked
        }
        restored = true
    }

    private func saveItems() {
        guard restored, inItsSession else { return }
        DiskCache.save(items, key: Self.key(list, done), userId: userId)
        if list == "tasks" && !done { publishTasks() }
        if isHabits { reportHabits() }
    }

    /// Today's habits only (the ones kept on this weekday).
    var today: [ListItem] { ordered.filter { $0.isScheduled(on: Date()) } }

    /// The evening nudge names today's habits not kept yet; each habit with a time rings
    /// on its days.
    private func reportHabits() {
        let todays = items.filter { $0.isScheduled(on: Date()) }
        NotificationManager.shared.setHabits(left: todays.filter { checkedToday[$0.id] == nil }.map(\.text),
                                             total: todays.count)
        NotificationManager.shared.sync(prefix: "habit.", items: Self.habitNotes(items))
    }

    /// Each habit with a time rings on its days: one daily request when that is every day,
    /// else one weekly request per day.
    static func habitNotes(_ habits: [ListItem]) -> [NotificationItem] {
        let title = AppLocale.isArabic ? "عادة" : "Habit"
        var notes: [NotificationItem] = []
        for habit in habits where !habit.isArchived {
            guard let at = EditTimes.clock(habit.habitTime) else { continue }
            let days = Set(habit.habitDays)
            if days.isEmpty || days.isSuperset(of: 1...7) {
                notes.append(NotificationItem(id: habit.id, title: title, body: habit.text,
                                              date: at, repeats: .daily))
                continue
            }
            for day in days.sorted() {
                // Any date on that weekday at that time: a weekly trigger matches weekday and clock.
                let shift = (day - Calendar.current.component(.weekday, from: at) + 7) % 7
                let date = Calendar.current.date(byAdding: .day, value: shift, to: at) ?? at
                notes.append(NotificationItem(id: "\(habit.id).\(day)", title: title, body: habit.text,
                                              date: date, repeats: .weekly))
            }
        }
        return notes
    }

    private func saveChecks() {
        guard restored, isHabits, inItsSession else { return }
        DiskCache.save(Checks(day: checksDay, checked: checkedToday),
                       key: "habits.checks", userId: userId)
        reportHabits()
    }

    func load(api: APIClient) async {
        restore(api)
        loadTask?.cancel()
        let gen = beginLoad()
        let task = Task { @MainActor in
            defer { endLoad(gen) }
            // Unsent changes first; while any wait, what is on the phone is the newer copy.
            await Outbox.shared.drain(api)
            guard Outbox.shared.isEmpty else { offline = true; return }
            let edits = localEdits
            let day = dayFormat.string(from: Date())
            do {
                let rows = try await api.listItems(list, done: done)
                let checks = isHabits ? try await todaysCheckIns(api: api) : [:]
                // A change made on the phone while it was on its way is newer than these rows.
                guard isCurrentLoad(gen), edits == localEdits else { return }
                let hidden = UndoCenter.shared.hidden
                applyLoad {
                    items = rows.filter { !hidden.contains($0.id) }
                    if isHabits {
                        checksDay = day
                        checkedToday = checks
                    }
                }
                markLoaded()
                if !done { SpotlightIndexer.indexItems(list: list, rows) }
            } catch {
                failLoad(error, generation: gen) { notify("blocks.errorLoad") }
            }
        }
        loadTask = task
        await task.value
    }

    /// The same list's other half (open ↔ done), every copy of it.
    private func editOther(_ change: (inout [ListItem]) -> Void) {
        editCopies(Self.live.all.filter { $0.list == list && $0.done != done && $0.restored },
                   rows: \.items, key: Self.key(list, !done), userId: userId, change)
    }

    /// This half's other copies (another screen showing the same rows).
    private func editTwins(_ change: (inout [ListItem]) -> Void) {
        for twin in Self.live.all where twin !== self && twin.list == list && twin.done == done && twin.restored {
            change(&twin.items)
        }
    }

    @discardableResult
    func add(api: APIClient, text: String, due: Date? = nil, priority: String? = nil) async -> String {
        await add(api: api, ItemDraft(text: text, due: due, important: priority == "high"))
    }

    /// Added from a line on a card or on top of a list: it shows at once, with «تراجع» on the
    /// bar to take it off again.
    func addWithUndo(api: APIClient, text: String) async {
        let id = await add(api: api, text: text)
        UndoCenter.shared.offer(String(format: LanguageManager.shared.s("blocks.addedToast"), text),
                                icon: "plus.circle.fill",
                                undo: { self.takeBack(api: api, id: id) })
    }

    /// «تراجع» on an add: off the list, and off the server.
    private func takeBack(api: APIClient, id: String) {
        let out: (inout [ListItem]) -> Void = { $0.removeAll { $0.id == id } }
        optimistic("blocks.errorSave", apply: { out(&self.items); self.editTwins(out) },
                   rollback: {}, call: { try await api.deleteItem(id: id) })
    }

    @discardableResult
    func add(api: APIClient, _ draft: ItemDraft) async -> String {
        restore(api)
        let data = Self.data(draft, isHabits: isHabits, keeping: nil)
        let priority: String? = draft.important ? "high" : nil
        let due = draft.due
        let text = draft.text
        let row = ListItem(id: ClientID.make(), list: list, text: text, done: false,
                           due: due.map { isoOut.string(from: $0) }, priority: priority, data: data)
        let append: (inout [ListItem]) -> Void = { $0.append(row) }
        let remove: (inout [ListItem]) -> Void = { $0.removeAll { $0.id == row.id } }
        optimistic("blocks.errorSave",
                   apply: { append(&self.items); self.editTwins(append) },
                   rollback: { remove(&self.items); self.editTwins(remove) },
                   call: { try await api.addItem(id: row.id, list: self.list, text: text, due: due,
                                                 priority: priority, data: data) })
        return row.id
    }

    /// «فضّي اللي تمّ»: the done ones go from this half at once; put back when the server did
    /// not take it. They stay kept with their dates («what did I buy this month?»).
    func hideDone(api: APIClient) async {
        guard done else { return }
        let before = items
        items = []
        clearNotice()
        do {
            _ = try await api.hideDoneItems(list)
        } catch {
            items = before
            notify("blocks.errorSave")
        }
    }

    /// The item's data with the draft's repeat (tasks) or days and time (habits), the rest kept.
    private static func data(_ draft: ItemDraft, isHabits: Bool,
                             keeping old: [String: JSONValue]?) -> [String: JSONValue]? {
        var d = ItemDraft.notes(draft, into: old ?? [:])
        if isHabits {
            d["days"] = draft.days.isEmpty ? nil : .array(draft.days.map { .number(Double($0)) })
            d["time"] = draft.time.map { .string($0) }
        } else {
            d["repeat"] = draft.repeatRule.map { .string($0) }
        }
        return d.isEmpty ? (old == nil ? nil : [:]) : d
    }

    /// The day turned since the ticks were made: they are cleared (yesterday's check-in
    /// stays in the log) and today's are fetched.
    func startNewDayIfNeeded(now: Date = Date()) {
        let today = dayFormat.string(from: now)
        guard isHabits, checksDay != today else { return }
        checksDay = today
        checkedToday = [:]
        if let api { Task { await load(api: api) } }
    }

    /// Today's check-ins: habit id → its entry id.
    private func todaysCheckIns(api: APIClient) async throws -> [String: String] {
        let today = dayFormat.string(from: Date())
        var todays: [String: String] = [:]
        for e in try await api.entries(kind: "habit", limit: 500,
                                       since: Calendar.current.startOfDay(for: Date())) {
            guard case .string(let date)? = e.data?["date"], date == today,
                  case .string(let habit)? = e.data?["habit_item_id"] else { continue }
            todays[habit] = e.id
        }
        return todays
    }

    /// Habits: every habit due today is kept, so today is a committed day.
    var todayComplete: Bool {
        let due = today
        return !due.isEmpty && due.allSatisfy { checkedToday[$0.id] != nil }
    }

    /// Ticks it done (or open again): it moves to the other half of the list.
    func toggle(api: APIClient, _ item: ListItem) {
        if isHabits { return checkIn(api: api, item) }
        if !item.done, let rule = item.repeatRule { return roll(api: api, item, rule: rule) }
        guard let idx = items.firstIndex(where: { $0.id == item.id }) else { return }
        var moved = item
        moved.done.toggle()
        if moved.done {
            offerUndo(api: api, moved)
            ReviewPrompter.shared.noteTaskDone()
        }
        let out: (inout [ListItem]) -> Void = { $0.removeAll { $0.id == item.id } }
        optimistic("blocks.errorSave",
                   apply: {
                       self.items.remove(at: idx)
                       self.editTwins(out)
                       self.editOther { $0.insert(moved, at: 0) }
                   },
                   rollback: {
                       self.items.insert(item, at: min(idx, self.items.count))
                       self.editTwins { $0.insert(item, at: min(idx, $0.count)) }
                       self.editOther { $0.removeAll { $0.id == item.id } }
                   },
                   call: { try await api.updateItem(id: item.id, done: moved.done) })
    }

    /// A repeating task is never closed: ticked, it moves to its next time (the server does
    /// the same, so both land on one date).
    private func roll(api: APIClient, _ item: ListItem, rule: String) {
        var next = item
        next.due = isoOut.string(from: Self.nextDue(NotificationManager.parseISO(item.due ?? ""), rule: rule))
        offerUndo(api: api, item)
        let put: (ListItem) -> (inout [ListItem]) -> Void = { row in
            { rows in if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i] = row } }
        }
        optimistic("blocks.errorSave",
                   apply: { put(next)(&self.items); self.editTwins(put(next)) },
                   rollback: { put(item)(&self.items); self.editTwins(put(item)) },
                   call: { try await api.updateItem(id: item.id, done: true) })
    }

    /// Counted from its own date each time: a month at a time, the 31st became the 28th for good.
    static func nextDue(_ due: Date?, rule: String, now: Date = Date()) -> Date {
        let cal = Calendar.current
        let (unit, step): (Calendar.Component, Int) = rule == "weekly" ? (.day, 7)
            : rule == "monthly" ? (.month, 1) : (.day, 1)
        let start = due ?? now
        var turns = 0
        var at = start
        repeat {
            turns += 1
            at = cal.date(byAdding: unit, value: step * turns, to: start) ?? now.addingTimeInterval(86_400)
        } while at <= now
        return at
    }

    /// «خلّصت … · تراجع» so a slip of the finger can be taken back. The offer holds the
    /// store, like a delete's does: its screen may close before «تراجع» is tapped.
    private func offerUndo(api: APIClient, _ item: ListItem) {
        UndoCenter.shared.offer(String(format: LanguageManager.shared.s("blocks.doneToast"), item.text),
                                icon: "checkmark.circle.fill",
                                undo: { self.undoDone(api: api, item) })
    }

    /// Puts a ticked one back as open (a repeating one back on its old date).
    private func undoDone(api: APIClient, _ item: ListItem) {
        if item.repeatRule != nil {
            var change = APIClient.ItemChange()
            change.due = .some(NotificationManager.parseISO(item.due ?? ""))
            let put: (inout [ListItem]) -> Void = { rows in
                if let i = rows.firstIndex(where: { $0.id == item.id }) { rows[i] = item }
            }
            optimistic("blocks.errorSave", apply: { put(&self.items); self.editTwins(put) },
                       rollback: {}, call: { try await api.updateItem(id: item.id, change) })
            return
        }
        var open = item
        open.done = false
        let back: (inout [ListItem]) -> Void = { rows in
            if !rows.contains(where: { $0.id == open.id }) { rows.insert(open, at: 0) }
        }
        optimistic("blocks.errorSave",
                   apply: {
                       back(&self.items)
                       self.editTwins(back)
                       self.editOther { $0.removeAll { $0.id == item.id } }
                   },
                   rollback: {
                       self.items.removeAll { $0.id == item.id }
                       self.editTwins { $0.removeAll { $0.id == item.id } }
                   },
                   call: { try await api.updateItem(id: item.id, done: false) })
    }

    /// Saves an edit in place; the row changes at once and comes back if the server refuses.
    func update(api: APIClient, _ item: ListItem, _ draft: ItemDraft) {
        guard let old = items.first(where: { $0.id == item.id }) else { return }
        var new = old
        new.text = draft.text
        var change = APIClient.ItemChange()
        if draft.text != old.text { change.text = draft.text }
        let priority = draft.important ? "high" : "normal"
        new.priority = priority
        if priority != (old.priority ?? "normal") { change.priority = priority }
        let data = Self.data(draft, isHabits: isHabits, keeping: old.data)
        if data != old.data {
            new.data = data
            change.data = data ?? [:]
        }
        if !isHabits, draft.due != NotificationManager.parseISOOrDay(old.due ?? "") {
            change.due = .some(draft.due)
            new.due = draft.due.map { isoOut.string(from: $0) }
        }
        put(api: api, new, over: old, change)
    }

    /// A habit put away, or brought back: off today's list and quiet, its days kept.
    func setArchived(api: APIClient, _ item: ListItem, _ archived: Bool) {
        guard let old = items.first(where: { $0.id == item.id }) else { return }
        var new = old
        var data = old.data ?? [:]
        data["archived"] = archived ? .bool(true) : nil
        new.data = data
        var change = APIClient.ItemChange()
        change.data = data
        put(api: api, new, over: old, change)
    }

    /// The changed row in every copy at once; the old one is back if the server refuses.
    private func put(api: APIClient, _ new: ListItem, over old: ListItem, _ change: APIClient.ItemChange) {
        let put: (ListItem) -> (inout [ListItem]) -> Void = { row in
            { rows in if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i] = row } }
        }
        optimistic("blocks.errorSave",
                   apply: { put(new)(&self.items); self.editTwins(put(new)) },
                   rollback: { put(old)(&self.items); self.editTwins(put(old)) },
                   call: { try await api.updateItem(id: old.id, change) })
    }

    func delete(api: APIClient, _ item: ListItem) {
        guard let idx = items.firstIndex(where: { $0.id == item.id }) else { return }
        let out: (inout [ListItem]) -> Void = { $0.removeAll { $0.id == item.id } }
        let back: (inout [ListItem]) -> Void = { rows in
            if !rows.contains(where: { $0.id == item.id }) { rows.insert(item, at: min(idx, rows.count)) }
        }
        deleteWithUndo(item.text, id: item.id,
                       remove: { self.items.remove(at: idx); self.editTwins(out) },
                       restore: { back(&self.items); self.editTwins(back) },
                       call: { try await api.deleteItem(id: item.id) })
    }

    /// Check in today (a `habit` log entry), or undo today's check-in.
    private func checkIn(api: APIClient, _ item: ListItem) {
        // A tick left from yesterday must not be undone as if it were today's.
        startNewDayIfNeeded()
        let habitStores = Self.live.all.filter { $0.isHabits && $0.restored }
        if let entryId = checkedToday[item.id] {
            optimistic("blocks.errorSave",
                       apply: {
                           for s in habitStores { s.checkedToday[item.id] = nil }
                           LogStore.removeEverywhere(entryId, kind: "habit", userId: self.userId)
                       },
                       rollback: {
                           for s in habitStores { s.checkedToday[item.id] = entryId }
                       },
                       call: { try await api.deleteEntry(id: entryId) })
            return
        }
        let entry = LogEntry(id: ClientID.make(), kind: "habit", text: item.text,
                             at: isoOut.string(from: Date()),
                             data: ["habit_item_id": .string(item.id),
                                    "date": .string(dayFormat.string(from: Date()))])
        LogStore.noteMade(entry)
        optimistic("blocks.errorSave",
                   apply: {
                       for s in habitStores { s.checkedToday[item.id] = entry.id }
                       LogStore.addEverywhere(entry, userId: self.userId)
                   },
                   rollback: {
                       for s in habitStores { s.checkedToday[item.id] = nil }
                       LogStore.removeEverywhere(entry.id, kind: "habit", userId: self.userId)
                   },
                   call: { try await api.addEntry(id: entry.id, kind: "habit", text: entry.text, data: entry.data) })
    }

    /// Tasks feed the home-screen widget and their due-time notifications.
    private func publishTasks() {
        let tasks = items.map { TaskItem(id: $0.id, text: $0.text, priority: $0.priority ?? "normal") }
        WidgetData.setOpenTasks(tasks)
        WidgetData.setActiveTasks(count: tasks.count)
        NotificationManager.shared.setOpenTasks(tasks.count)
        let title = AppLocale.isArabic ? "مهمة" : "Task"
        let notes = items.compactMap { item -> NotificationItem? in
            guard let date = NotificationManager.parseISO(item.due ?? ""), date > Date() else { return nil }
            // An important task with a time rings like an alarm.
            return NotificationItem(id: item.id, title: title, body: item.text, date: date,
                                    alarm: item.priority == "high")
        }
        NotificationManager.shared.sync(prefix: "task.", items: notes)
    }
}
