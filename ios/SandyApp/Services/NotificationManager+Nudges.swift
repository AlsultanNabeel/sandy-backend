import Foundation
import UserNotifications

extension NotificationManager {
    // MARK: - Proactive nudges (local)

    /// Shared root so they never collide with per-item prefixes, and reschedule replaces.
    static let proactivePrefix = "proactive."
    static let awayID = "proactive.away"
    static let weeklyID = "proactive.weekly"
    static let headsUpPrefix = "proactive.headsUp."
    static let morningID = "proactive.morning"
    static let habitsID = "proactive.habits"

    /// What the morning and evening nudges would say now; nil with no one signed in.
    func nudgeInputs() -> NudgeInputs? {
        knownLock.lock()
        defer { knownLock.unlock() }
        return signedIn ? NudgeInputs(tasks: openTasks, habitsLeft: habitsLeft, habits: habitsTotal) : nil
    }

    struct NudgeInputs {
        let tasks: Int
        let habitsLeft: [String]
        let habits: Int
    }

    /// A notification's next ring, under the id it is scheduled by.
    struct Ring {
        let id: String
        let item: NotificationItem
        let next: Date
    }

    /// A session began: the stores' counts and items are scheduled from now on. Until then,
    /// and after `clearForSignOut`, nothing is (the sign-in screen must not ring the last
    /// account's habit names on the lock screen).
    func sessionBegan() {
        knownLock.lock()
        signedIn = true
        knownLock.unlock()
    }

    var isSignedIn: Bool {
        knownLock.lock()
        defer { knownLock.unlock() }
        return signedIn
    }

    func setOpenTasks(_ count: Int) {
        knownLock.lock()
        guard signedIn else { knownLock.unlock(); return }
        openTasks = count
        knownLock.unlock()
        scheduleProactiveNudges()
    }

    func setHabits(left: [String], total: Int) {
        knownLock.lock()
        guard signedIn else { knownLock.unlock(); return }
        habitsLeft = left
        habitsTotal = total
        knownLock.unlock()
        scheduleProactiveNudges()
    }

    /// Safe to call often: away ping 48h ahead (pushed on each open), heads-up 60 min before
    /// today's timed items, weekly Friday 19:00. Clears them when notifications are denied.
    /// Profile › Notifications changed: everything the phone rings is scheduled again.
    func preferencesChanged() {
        knownLock.lock()
        let anything = !knownItems.isEmpty
        knownLock.unlock()
        if anything && isSignedIn { rearm() }
        scheduleProactiveNudges()
    }

    func scheduleProactiveNudges() {
        guard let inputs = nudgeInputs() else { return }
        let tasks = inputs.tasks, left = inputs.habitsLeft, habitCount = inputs.habits
        knownLock.lock()
        let known = knownItems
        knownLock.unlock()
        center.notificationsAllowed { [weak self] allowed in
            guard let self else { return }
            // Denied, or proactive nudges switched off in Profile › Notifications.
            guard allowed, NotificationPrefs.current.proactive else {
                self.center.getPendingNotificationRequests { reqs in
                    let ours = reqs.map(\.identifier).filter { $0.hasPrefix(Self.proactivePrefix) }
                    self.center.removePendingNotificationRequests(withIdentifiers: ours)
                }
                return
            }
            let lang = AppLocale.lang

            // (a) صارلك يومين — same id, replaces the previous one.
            self.addProactive(
                id: Self.awayID,
                title: translate(lang, "blocks.notif.away.title"),
                body: translate(lang, "blocks.notif.away.body"),
                trigger: UNTimeIntervalNotificationTrigger(timeInterval: 48 * 3600, repeats: false))

            // (c) the week runs Saturday to Friday: asked on its last evening.
            // Weekday 6 is Friday in the Gregorian calendar.
            var friday = DateComponents()
            friday.weekday = 6
            friday.hour = 19
            friday.minute = 0
            self.addProactive(
                id: Self.weeklyID,
                title: translate(lang, "blocks.notif.weekly.title"),
                body: translate(lang, "blocks.notif.weekly.body"),
                trigger: UNCalendarNotificationTrigger(dateMatching: friday, repeats: true))

            // (d) good morning with the day in one line, the next 8:30.
            let morning = Self.next(hour: 8, minute: 30)
            let reminders = (known["reminder."] ?? []).filter {
                $0.repeats == .daily || Calendar.current.isDate($0.date, inSameDayAs: morning)
            }.count
            let busy = tasks + reminders + habitCount > 0
            self.addProactive(
                id: Self.morningID,
                title: translate(lang, "blocks.notif.morning.title"),
                body: busy ? String(format: translate(lang, "blocks.notif.morning.body"),
                                    counted(lang, "blocks.notif.morning.tasks", tasks),
                                    counted(lang, "blocks.notif.morning.reminders", reminders),
                                    counted(lang, "blocks.notif.morning.habits", habitCount))
                           : translate(lang, "blocks.notif.morning.free"),
                trigger: Self.at(morning))

            // (e) at nine in the evening, the habits not kept yet today.
            let evening = Calendar.current.date(bySettingHour: 21, minute: 0, second: 0, of: Date()) ?? Date()
            if left.isEmpty || evening <= Date() {
                self.center.removePendingNotificationRequests(withIdentifiers: [Self.habitsID])
            } else {
                self.addProactive(
                    id: Self.habitsID,
                    title: translate(lang, "blocks.notif.habits.title"),
                    body: String(format: translate(lang, "blocks.notif.habits.body"),
                                 left.prefix(3).joined(separator: lang == .ar ? "، " : ", ")),
                    trigger: Self.at(evening))
            }

            // (b) heads-up an hour before today's timed tasks/reminders.
            let heads = Self.headsUps(known: known, now: Date())
            let wanted = Set(heads.map(\.id))
            self.center.getPendingNotificationRequests { reqs in
                let stale = reqs.map(\.identifier).filter {
                    $0.hasPrefix(Self.headsUpPrefix) && !wanted.contains($0)
                }
                self.center.removePendingNotificationRequests(withIdentifiers: stale)
                for h in heads {
                    // An hour before a moment: a moment too.
                    let comps = Calendar.current.dateComponents(
                        [.timeZone, .year, .month, .day, .hour, .minute], from: h.date)
                    self.addProactive(
                        id: h.id,
                        title: translate(lang, "blocks.notif.headsUp.title"),
                        body: String(format: translate(lang, "blocks.notif.headsUp.body"), h.text),
                        trigger: UNCalendarNotificationTrigger(dateMatching: comps, repeats: false))
                }
            }
        }
    }

    /// Skips heads-ups that are past or coincide (±1 min) with another notification.
    /// A task at 09:00 sharp means "no time" (its store's default) and is skipped.
    private static func headsUps(known: [String: [NotificationItem]],
                                 now: Date) -> [HeadsUp] {
        let cal = Calendar.current
        let allDates = known.values.flatMap { $0.map(\.date) }
        var out: [HeadsUp] = []
        for prefix in ["task.", "reminder."] {
            for it in known[prefix] ?? [] {
                guard cal.isDateInToday(it.date) else { continue }
                let at = it.date.addingTimeInterval(-3600)
                guard at > now else { continue }
                if prefix == "task." {
                    let c = cal.dateComponents([.hour, .minute, .second], from: it.date)
                    if c.hour == 9 && c.minute == 0 && (c.second ?? 0) == 0 { continue }
                }
                if allDates.contains(where: { abs($0.timeIntervalSince(at)) < 60 }) { continue }
                out.append(HeadsUp(id: headsUpPrefix + prefix + it.id, text: it.body, date: at))
            }
        }
        return Array(out.sorted { $0.date < $1.date }.prefix(headsUpLimit))
    }

    /// Today at that time, or tomorrow when it has passed.
    private static func next(hour: Int, minute: Int) -> Date {
        let cal = Calendar.current
        let today = cal.date(bySettingHour: hour, minute: minute, second: 0, of: Date()) ?? Date()
        return today > Date() ? today : cal.date(byAdding: .day, value: 1, to: today) ?? today
    }

    private static func at(_ date: Date) -> UNCalendarNotificationTrigger {
        UNCalendarNotificationTrigger(
            dateMatching: Calendar.current.dateComponents([.year, .month, .day, .hour, .minute], from: date),
            repeats: false)
    }

    private struct HeadsUp {
        let id: String
        let text: String
        let date: Date
    }

    /// Rings now (a second from now), e.g. the budget passing its mark; one of Sandy's
    /// nudges, so not with them switched off or no one signed in.
    func notifyNow(title: String, body: String) {
        guard isSignedIn, NotificationPrefs.current.proactive else { return }
        addProactive(id: Self.proactivePrefix + "now." + UUID().uuidString, title: title, body: body,
                     trigger: UNTimeIntervalNotificationTrigger(timeInterval: 1, repeats: false))
    }

    private func addProactive(id: String, title: String, body: String,
                              trigger: UNNotificationTrigger) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        Self.applyQuiet(content, at: (trigger as? UNCalendarNotificationTrigger)?.nextTriggerDate()
                        ?? (trigger as? UNTimeIntervalNotificationTrigger)?.nextTriggerDate())
        center.add(UNNotificationRequest(identifier: id, content: content, trigger: trigger),
                   withCompletionHandler: nil)
    }

    /// هوية ثابتة بتستبدل القديم. الماضي يُتجاهل.
    func schedule(id: String, title: String, body: String, at date: Date,
                  repeats: NotificationRepeat = .none,
                  category: String? = nil,
                  userInfo: [String: String] = [:],
                  alarm: Bool = false, breaksFocus: Bool = false) {
        guard date > Date() || repeats != .none else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        var info = userInfo
        // An alarm keeps to a Focus and the quiet hours like anything else, unless this alarm
        // was set to pass them (time-sensitive).
        let silenced = !(alarm && breaksFocus) && NotificationPrefs.current.isQuiet(date)
        if alarm {
            info[Self.alarmKey] = "1"
            if breaksFocus { info[Self.focusKey] = "1" }
        }
        if alarm && !silenced {
            content.sound = UNNotificationSound(named: Self.alarmSound)
            content.interruptionLevel = breaksFocus ? .timeSensitive : .active
        } else {
            Self.applyQuiet(content, at: date)
        }
        // الحمولة بتخلّي الزرّ ينفّذ بلا ما يفتح التطبيق.
        if let category { content.categoryIdentifier = category }
        if !info.isEmpty {
            var payload: [AnyHashable: Any] = [:]
            for (key, value) in info { payload[key] = value }
            content.userInfo = payload
        }
        if alarm && !silenced && repeats == .none {
            // Unanswered, it rings again, twice, a couple of minutes apart.
            for n in 1...Self.alarmAgainCount {
                let later = date.addingTimeInterval(TimeInterval(n * Self.alarmAgainMinutes * 60))
                let again = UNTimeIntervalNotificationTrigger(timeInterval: later.timeIntervalSinceNow,
                                                              repeats: false)
                center.add(UNNotificationRequest(identifier: id + Self.againSuffix + String(n),
                                                 content: content, trigger: again),
                           withCompletionHandler: nil)
            }
        }
        center.add(UNNotificationRequest(identifier: id, content: content,
                                         trigger: Self.trigger(at: date, repeats: repeats)),
                   withCompletionHandler: nil)
    }

    /// The matching components decide the repeat: time of day, plus weekday or day of month.
    /// A one-off is a moment (it keeps it across a zone change, like the server's); a repeat
    /// is a time on whatever clock the phone is on (the server moves it the same way).
    private static func trigger(at date: Date, repeats: NotificationRepeat) -> UNCalendarNotificationTrigger {
        let fields: Set<Calendar.Component>
        switch repeats {
        case .none:    fields = [.timeZone, .year, .month, .day, .hour, .minute]
        case .daily:   fields = [.hour, .minute]
        case .weekly:  fields = [.weekday, .hour, .minute]
        case .monthly: fields = [.day, .hour, .minute]
        }
        return UNCalendarNotificationTrigger(dateMatching: Calendar.current.dateComponents(fields, from: date),
                                             repeats: repeats != .none)
    }

    /// A repeat whose first time is later than its trigger would first match (a daily one
    /// that starts next Monday) rings that first time as a one-off; the next sync after it
    /// rings, by then within one repeat of now, schedules the repeat itself.
    static func firstRing(_ item: NotificationItem, after now: Date) -> NotificationItem {
        guard item.repeats != .none, item.date > now,
              let natural = trigger(at: item.date, repeats: item.repeats).nextTriggerDate(),
              natural < item.date.addingTimeInterval(-60) else { return item }
        var first = item
        first.repeats = .none
        return first
    }

    /// When it would ring next; nil for a one-off already past.
    static func nextRing(_ item: NotificationItem, after now: Date) -> Date? {
        if item.repeats == .none { return item.date > now ? item.date : nil }
        return trigger(at: item.date, repeats: item.repeats).nextTriggerDate()
    }
}
