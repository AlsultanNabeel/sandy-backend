import Combine
import SwiftUI

// MARK: - Reminders

/// Upcoming reminders; the phone rings them as local notifications.
@MainActor
final class SchedulesStore: LoadableStore {
    private static let live = LiveStores<SchedulesStore>()

    let kind: String
    @Published var items: [ScheduleItem] = [] { didSet { noteEdit(); saveItems() } }
    private var userId: String?
    private var restored = false

    init(kind: String = "reminder") {
        self.kind = kind
        super.init()
        Self.live.add(self)
    }

    private var cacheKey: String { "schedules.\(kind)" }

    private func restore(_ api: APIClient) {
        guard !restored else { return }
        userId = api.currentUserId
        if let cached = DiskCache.load([ScheduleItem].self, key: cacheKey, userId: userId) {
            items = cached
            hasSnapshot = true
        }
        restored = true
    }

    private func saveItems() {
        guard restored, inItsSession else { return }
        DiskCache.save(items, key: cacheKey, userId: userId)
        publish()
    }

    func load(api: APIClient) async {
        restore(api)
        let gen = beginLoad()
        defer { endLoad(gen) }
        await Outbox.shared.drain(api)
        guard Outbox.shared.isEmpty else { offline = true; return }
        let edits = localEdits
        do {
            let rows = try await api.schedules(kind: kind)
            guard isCurrentLoad(gen), edits == localEdits else { return }
            let hidden = UndoCenter.shared.hidden
            applyLoad { items = Self.byTime(rows.filter { !hidden.contains($0.id) }) }
            markLoaded()
            if kind == "reminder" { SpotlightIndexer.indexReminders(items) }
        } catch {
            failLoad(error, generation: gen) { notify("blocks.errorLoad") }
        }
    }

    private static func byTime(_ rows: [ScheduleItem]) -> [ScheduleItem] {
        rows.sorted {
            (NotificationManager.parseISO($0.fireAt) ?? .distantFuture)
                < (NotificationManager.parseISO($1.fireAt) ?? .distantFuture)
        }
    }

    /// Every copy of this kind's reminders, this one included.
    private func everywhere(_ change: @escaping (inout [ScheduleItem]) -> Void) {
        editCopies(Self.live.all.filter { $0.kind == kind && $0.restored }, rows: \.items,
                   key: cacheKey, userId: userId) { rows in
            change(&rows)
            rows = Self.byTime(rows)
        }
    }

    /// A banner button (done / delete) took a reminder away while no screen was asked:
    /// every copy of the reminders follows.
    static func bannerRemoved(id: String, userId: String?) {
        bannerEdit(userId: userId) { rows in rows.removeAll { $0.id == id } }
    }

    /// «Later» on a banner: the row that will ring (`snoozed`) is in every copy.
    static func bannerSnoozed(_ ring: ScheduleItem, userId: String?) {
        bannerEdit(userId: userId) { rows in upsert(ring, into: &rows) }
    }

    /// The reminders fetched again (back in front, a silent push): into the store on screen,
    /// or one made for it, which schedules them and tells the server.
    static func reloadReminders(api: APIClient) async {
        let store = live.all.first { $0.kind == "reminder" } ?? SchedulesStore()
        await store.load(api: api)
    }

    /// A reminder added away from the screens (Siri): every copy has it, and with no store
    /// open the phone's reminders are scheduled again from the copy on disk.
    static func addedElsewhere(_ row: ScheduleItem, userId: String?) {
        let stores = live.all.filter { $0.kind == "reminder" && $0.restored }
        bannerEdit(userId: userId) { rows in upsert(row, into: &rows) }
        guard stores.isEmpty else { return }
        var rows = DiskCache.load([ScheduleItem].self, key: "schedules.reminder", userId: userId) ?? []
        if !rows.contains(where: { $0.id == row.id }) {
            rows = byTime(rows + [row])
            DiskCache.save(rows, key: "schedules.reminder", userId: userId)
        }
        NotificationManager.shared.sync(prefix: "reminder.", items: notes(rows))
    }

    private static func bannerEdit(userId: String?, _ change: (inout [ScheduleItem]) -> Void) {
        editCopies(live.all.filter { $0.kind == "reminder" && $0.restored }, rows: \.items,
                   key: "schedules.reminder", userId: userId) { rows in
            change(&rows)
            rows = byTime(rows)
        }
    }

    private static func upsert(_ row: ScheduleItem, into rows: inout [ScheduleItem]) {
        if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i] = row } else { rows.append(row) }
    }

    /// The row that rings `minutes` from now after «later», as the server makes it: a
    /// one-off itself at the new time, a repeat a one-time copy under a new id (its payload
    /// kept, so an alarm stays an alarm) while its series stays where it is.
    static func snoozed(_ item: ScheduleItem, minutes: Int, now: Date = Date()) -> ScheduleItem {
        let at = isoOut.string(from: now.addingTimeInterval(TimeInterval(minutes * 60)))
        guard !(item.recurrence ?? "").isEmpty else {
            var moved = item
            moved.fireAt = at
            moved.status = "pending"
            return moved
        }
        return ScheduleItem(id: ClientID.make(), kind: item.kind, text: item.text, fireAt: at,
                            recurrence: "", status: "pending", payload: item.payload)
    }

    private static func rule(_ name: String?) -> String? {
        name.map { "FREQ=" + $0.uppercased() }
    }

    /// The alarm flags a reminder carries: none for a plain one.
    static func alarmPayload(_ alarm: ReminderAlarm) -> [String: JSONValue]? {
        guard alarm.on else { return nil }
        return ["important": .bool(true), "break_focus": .bool(alarm.breaksFocus)]
    }

    func add(api: APIClient, text: String, at: Date, recurrence: String?,
             alarm: ReminderAlarm = ReminderAlarm()) async -> Bool {
        restore(api)
        let payload = Self.alarmPayload(alarm)
        let row = ScheduleItem(id: ClientID.make(), kind: kind, text: text, fireAt: isoOut.string(from: at),
                               recurrence: Self.rule(recurrence) ?? "", status: "pending",
                               payload: payload)
        optimistic("blocks.errorSave",
                   apply: { self.everywhere { $0.append(row) } },
                   rollback: { self.everywhere { $0.removeAll { $0.id == row.id } } },
                   call: { try await api.addSchedule(id: row.id, kind: self.kind, text: text, at: at,
                                                     recurrence: recurrence, payload: payload) })
        return true
    }

    func delete(api: APIClient, _ item: ScheduleItem) {
        deleteWithUndo(item.text, id: item.id,
                       remove: { self.takeOff(item) },
                       restore: { self.everywhere { rows in
                           if !rows.contains(where: { $0.id == item.id }) { rows.append(item) }
                       } },
                       call: { try await api.deleteSchedule(id: item.id) })
    }

    /// Already done: a one-off is closed. A repeating one stays for its next time.
    func complete(api: APIClient, _ item: ScheduleItem) {
        drop(item) { try await api.updateSchedule(id: item.id, status: "cancelled") }
    }

    /// Takes it off the list now and puts it back if the server refuses.
    private func drop(_ item: ScheduleItem, call: @escaping () async throws -> Void) {
        optimistic("blocks.errorSave",
                   apply: { self.takeOff(item) },
                   rollback: { self.everywhere { rows in
                       if !rows.contains(where: { $0.id == item.id }) { rows.append(item) }
                   } },
                   call: call)
    }

    /// Off every copy, and an alarm that just rang does not ring its times more.
    private func takeOff(_ item: ScheduleItem) {
        if kind == "reminder" { NotificationManager.shared.forget(prefix: "reminder.", id: item.id) }
        everywhere { $0.removeAll { $0.id == item.id } }
    }

    private func replace(_ row: ScheduleItem) {
        everywhere { rows in if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i] = row } }
    }

    /// What the detail card saves of a reminder; `recurrence` is the card's choice, nil for once.
    struct Edit {
        let text: String
        let at: Date
        let recurrence: String?
        let alarm: ReminderAlarm
    }

    /// Edit text, time or repeat.
    func update(api: APIClient, _ item: ScheduleItem, _ edit: Edit) async -> Bool {
        let text = edit.text, at = edit.at, recurrence = edit.recurrence, alarm = edit.alarm
        // Measured against the row as it is now: a detail card saves the same row more than once.
        let item = items.first { $0.id == item.id } ?? item
        let moved = NotificationManager.parseISO(item.fireAt).map { abs($0.timeIntervalSince(at)) >= 60 } ?? true
        // The card knows four plain repeats: only a choice he changed is sent, or «every Monday
        // and Wednesday» became every week the day he fixed a word.
        let repeats = EditTimes.repeatName(item.recurrence) == (recurrence ?? "") ? nil : recurrence ?? ""
        var new = item
        new.text = text
        if let repeats { new.recurrence = repeats.isEmpty ? "" : Self.rule(repeats) }
        if moved { new.fireAt = isoOut.string(from: at) }
        var payload: [String: JSONValue]?
        if alarm != ReminderAlarm(item) {
            payload = (item.payload ?? [:]).merging(["important": .bool(alarm.on),
                                                     "break_focus": .bool(alarm.on && alarm.breaksFocus)]) { $1 }
            new.payload = payload
        }
        optimistic("blocks.errorSave",
                   apply: { self.replace(new) },
                   rollback: { self.replace(item) },
                   call: { try await api.updateSchedule(id: item.id, at: moved ? at : nil,
                                                        text: text == item.text ? nil : text,
                                                        recurrence: repeats, payload: payload) })
        return true
    }

    /// Later: it rings again `minutes` from now (`snoozed`), through the snooze route.
    func snooze(api: APIClient, _ item: ScheduleItem, minutes: Int) {
        let ring = Self.snoozed(item, minutes: minutes)
        let copy = ring.id != item.id
        optimistic("blocks.errorSave",
                   apply: { self.everywhere { Self.upsert(ring, into: &$0) } },
                   rollback: { self.everywhere { rows in
                       if copy { rows.removeAll { $0.id == ring.id } } else { Self.upsert(item, into: &rows) }
                   } },
                   call: { try await api.snoozeSchedule(id: item.id, minutes: minutes, at: ring.fireAt,
                                                        copyId: copy ? ring.id : nil) })
    }

    private func publish() {
        // Only reminders ring on the phone; a message to future self arrives in chat.
        guard kind == "reminder" else { return }
        // Same prefix the old reminders used, so their notifications are replaced, not doubled.
        NotificationManager.shared.sync(prefix: "reminder.", items: Self.notes(items))
        WidgetData.setUpcomingReminders(Self.upcoming(items))
    }

    /// The widget's next rings: each reminder's next one (a repeat's from its rule), soonest first.
    static func upcoming(_ rows: [ScheduleItem], now: Date = Date()) -> UpcomingReminders {
        let rings = notes(rows).compactMap { note in
            NotificationManager.nextRing(note, after: now).map { UpcomingReminders.Ring(text: note.body, at: $0) }
        }
        return UpcomingReminders(rings: Array(rings.sorted { $0.at < $1.at }.prefix(UpcomingReminders.limit)))
    }

    /// What the phone rings for these reminders.
    private static func notes(_ rows: [ScheduleItem]) -> [NotificationItem] {
        let title = AppLocale.isArabic ? "تذكير" : "Reminder"
        return rows.compactMap { s -> NotificationItem? in
            guard let date = NotificationManager.parseISO(s.fireAt) else { return nil }
            let rule = s.recurrence ?? ""
            // The category puts «later / done / delete» on the banner; the info lets them act
            // while the app is closed.
            return NotificationItem(id: s.id, title: title, body: s.text, date: date,
                                    repeats: NotificationRepeat(rrule: rule),
                                    category: NotificationManager.reminderCategory,
                                    userInfo: [NotificationManager.reminderIdKey: s.id,
                                               NotificationManager.reminderRecurrenceKey: rule],
                                    alarm: s.isAlarm, breaksFocus: s.breaksFocus)
        }
    }
}
