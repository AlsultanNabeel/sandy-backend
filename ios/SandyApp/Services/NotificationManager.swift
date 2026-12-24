import Foundation
import OSLog
import UserNotifications
#if canImport(UIKit)
import UIKit
#endif

// هوية الإشعار = بادئة النوع + هوية العنصر، فإعادة الجدولة تستبدل القديم بلا تكرار.
// UNUserNotificationCenter آمن من أي خيط، فما نعزل الصنف بـ main actor.

final class NotificationManager: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
    static let shared = NotificationManager()
    /// The system's center; a test swaps in its own.
    var center: NotificationScheduler = UNUserNotificationCenter.current()

    /// النقر على إشعار → الواجهة تفتح شاشتها وتصفّره.
    @Published var pendingRoute: NotifRoute?

    /// يزيد كل ما زرّ بإشعار تذكير غيّر شي بالخادم، فشاشة التذكيرات تعيد الجلب.
    @Published var remindersChanged = 0

    /// آخر توكن APNs (hex) محفوظ حتى لو وصل قبل ما يُضبط المستمع.
    var onDeviceToken: ((String) -> Void)?
    private(set) var lastDeviceToken: String?

    private override init() {
        super.init()
        // حتى يطلع الإشعار كبانر والتطبيق مفتوح، ونمسك النقر.
        center.delegate = self
        // أزرار التذكير لازم تتسجّل قبل أي إشعار: النظام ممكن يشغّل التطبيق بالخلفية لضغطة زر.
        registerReminderCategory()
        // مع كل رجوع للواجهة نعيد الجدولة، فإشعار «صارلك يومين» بيتأجّل.
        #if canImport(UIKit)
        NotificationCenter.default.addObserver(
            forName: UIApplication.didBecomeActiveNotification,
            object: nil, queue: .main
        ) { _ in
            NotificationManager.shared.scheduleProactiveNudges()
        }
        #endif
    }

    /// آمن للنداء المتكرّر — النظام يعرض الطلب مرّة، والتسجيل idempotent.
    func requestAuthorization() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            guard granted else { return }
            #if canImport(UIKit)
            DispatchQueue.main.async {
                UIApplication.shared.registerForRemoteNotifications()
            }
            #endif
        }
    }

    /// لو ما في مستمع بعد، نحتفظ بالتوكن لآخر.
    func handleDeviceToken(_ deviceToken: Data) {
        let hex = deviceToken.map { String(format: "%02x", $0) }.joined()
        lastDeviceToken = hex
        onDeviceToken?(hex)
    }

    /// يرفع أي توكن وصل قبل ضبط المستمع.
    func bindDeviceToken(_ handler: @escaping (String) -> Void) {
        onDeviceToken = handler
        if let t = lastDeviceToken { handler(t) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification,
                                withCompletionHandler completionHandler:
                                    @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound, .list])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        // Answered: an alarm's follow-up rings are not needed any more.
        clearAgain(response.notification.request.identifier)
        // زرّ على تذكير: بيشتغل حتى لو التطبيق مش شغّال (بيقلع بالخلفية، والتوكن من الـKeychain).
        if let action = ReminderNotificationAction(rawValue: response.actionIdentifier),
           let reminderId = response.notification.request.content
               .userInfo[Self.reminderIdKey] as? String,
           !reminderId.isEmpty {
            perform(action, reminderId: reminderId,
                    notification: response.notification.request,
                    completion: completionHandler)
            return
        }

        let route = Self.route(kind: response.notification.request.content.userInfo["kind"] as? String,
                               identifier: response.notification.request.identifier)
        if let route {
            DispatchQueue.main.async { self.pendingRoute = route }
        }
        completionHandler()
    }

    /// A server push carries its `kind` (a reminder opens the reminders, the weekly summary its
    /// suggestions, anything else Today); a local one is known by its id's prefix. nil = just
    /// opens the app.
    static func route(kind: String?, identifier: String) -> NotifRoute? {
        if kind == "reminder" { return .reminders }
        if kind == "weekly_summary" { return .suggestions }
        if kind != nil { return .dailyNudge }
        return route(forIdentifier: identifier)
    }

    private static func route(forIdentifier id: String) -> NotifRoute? {
        if id.hasPrefix(weeklyID) { return .insights }
        if id.hasPrefix(headsUpPrefix + "task.") { return .tasks }
        if id.hasPrefix(headsUpPrefix) { return .reminders }
        if id.hasPrefix("reminder.") { return .reminders }
        if id.hasPrefix("task.") { return .tasks }
        if id.hasPrefix("future.") { return .future }
        return nil
    }

    /// What Profile › Notifications calls «reminders»: reminders, timed tasks, habits.
    private static let reminderPrefixes: Set<String> = ["reminder.", "task.", "habit."]

    /// This kind's items are now `items`: everything known is scheduled again. Nothing with
    /// no one signed in.
    func sync(prefix: String, items: [NotificationItem]) {
        guard isSignedIn else { return }
        // عناصر كل نوع، منها بتنبني تنبيهات «بعد ساعة».
        knownLock.lock()
        knownItems[prefix] = items
        knownLock.unlock()
        rearm()
        scheduleProactiveNudges()
    }

    /// Requests the items may take: the system keeps sixty-four and drops the rest without a
    /// word, and the nudges, the heads-ups and an alert now need the others.
    static let itemBudget = 50
    static let headsUpLimit = 6

    /// Replaces the pending requests of every kind known in this run with its items, the
    /// nearest first while they fit under `itemBudget` (an alarm takes three; a kind not
    /// reported yet, after a launch with no screen, is left as it is and counted). Switched
    /// off in Profile › Notifications, nothing of these kinds rings (they stay known, so
    /// turning it back on brings them back). Then the server hears which reminders are armed.
    func rearm() {
        knownLock.lock()
        let known = knownItems
        knownLock.unlock()
        let now = Date()
        let candidates = (NotificationPrefs.current.reminders ? known : [:])
            .filter { Self.reminderPrefixes.contains($0.key) }
            .flatMap { prefix, items in
                items.compactMap { raw -> Ring? in
                    let it = prefix == "reminder." ? Self.firstRing(raw, after: now) : raw
                    return Self.nextRing(it, after: now).map { Ring(id: prefix + it.id, item: it, next: $0) }
                }
            }
            .sorted { $0.next < $1.next }
        // Repeats held here as their first ring only.
        let once = Set(candidates.filter { $0.item.repeats == .none }.map(\.item.id))
            .intersection((known["reminder."] ?? []).filter { $0.repeats != .none }.map(\.id))
        center.getPendingNotificationRequests { [weak self] reqs in
            guard let self else { return }
            let ids = reqs.map(\.identifier)
            // An alarm that just rang is off the server's list, and still rings its two times
            // more unless he answered it (`clearAgain`) or took it away here (`forget`).
            let next = Set(candidates.map(\.id))
            let ringing = NotificationPrefs.current.reminders ? Set(ids.filter { id in
                let base = Self.baseId(id)
                return base != id && !ids.contains(base) && !next.contains(base)
            }) : []
            let stale = ids.filter { id in
                !ringing.contains(id) && known.keys.contains { id.hasPrefix($0) }
            }
            let others = ids.filter { id in
                !stale.contains(id) && Self.reminderPrefixes.contains { id.hasPrefix($0) }
            }.count
            var left = Self.itemBudget - others
            var wanted: [(String, NotificationItem)] = []
            for c in candidates {
                let cost = c.item.alarm && c.item.repeats == .none ? 1 + Self.alarmAgainCount : 1
                guard cost <= left else { continue }
                left -= cost
                wanted.append((c.id, c.item))
            }
            self.center.removePendingNotificationRequests(withIdentifiers: stale)
            for (id, it) in wanted {
                self.schedule(id: id, title: it.title, body: it.body,
                              at: it.date, repeats: it.repeats,
                              category: it.category, userInfo: it.userInfo,
                              alarm: it.alarm, breaksFocus: it.breaksFocus)
            }
            // Only what was really scheduled: the server pushes the rest.
            self.center.getPendingNotificationRequests { now in
                let armed = Set(now.map(\.identifier).filter { $0.hasPrefix("reminder.") }
                    .map { String(Self.baseId($0).dropFirst("reminder.".count)) })
                if known["reminder."] != nil {
                    self.reportArmed(armed.sorted(), once: armed.intersection(once).sorted())
                }
            }
        }
    }

    /// One item gone with no store open to report it: it is known and scheduled no more.
    func forget(prefix: String, id: String) {
        knownLock.lock()
        knownItems[prefix]?.removeAll { $0.id == id }
        knownLock.unlock()
        let ids = [prefix + id, Self.headsUpPrefix + prefix + id]
            + (1...Self.alarmAgainCount).map { prefix + id + Self.againSuffix + String($0) }
        center.removePendingNotificationRequests(withIdentifiers: ids)
        center.removeDeliveredNotifications(withIdentifiers: ids)
    }

    // MARK: - Armed reminders (the server pushes the others)

    /// The client the banner buttons and the armed set are sent with, and the pause that
    /// gathers a burst of syncs into one report; tests set both.
    var client: () -> APIClient = { APIClient(baseURL: Backend.currentURL) }
    static var armDelay: UInt64 = 1_000_000_000
    private var armTask: Task<Void, Never>?
    /// The last set (and its repeats held for one ring), sent again once the push token is
    /// registered.
    private var armedIds: (ids: [String], once: [String])?

    /// `POST /api/schedules/armed` with this phone's whole set; only the newest matters, so
    /// it is not queued, and with no push token there is nothing to tell.
    private func reportArmed(_ ids: [String], once: [String]) {
        DispatchQueue.main.async {
            self.armedIds = (ids, once)
            self.armTask?.cancel()
            guard let token = self.lastDeviceToken, self.isSignedIn else { return }
            let api = self.client()
            self.armTask = Task { @MainActor in
                try? await Task.sleep(nanoseconds: Self.armDelay)
                guard !Task.isCancelled else { return }
                try? await api.reportArmed(token: token, ids: ids, once: once)
            }
        }
    }

    /// The push token reached the server: the set waiting for it goes now.
    @MainActor
    func pushTokenRegistered() {
        if let set = armedIds { reportArmed(set.ids, once: set.once) }
    }

    /// Signing out: the server hears this phone holds none, then forgets its token (both
    /// with the session that is ending), so it pushes again instead of counting on it.
    @MainActor
    func leave(api: APIClient, bearer: String) async {
        armTask?.cancel()
        armedIds = nil
        guard let token = lastDeviceToken else { return }
        try? await api.reportArmed(token: token, ids: [], once: [], bearer: bearer)
        try? await api.unregisterPushToken(token, bearer: bearer)
    }

    /// Local notifications ring without re-checking the session, so clear everything (and
    /// `knownItems`, which nudges rebuild from) or the next account gets these reminders.
    func clearForSignOut() {
        knownLock.lock()
        signedIn = false
        knownItems.removeAll()
        openTasks = 0
        habitsLeft = []
        habitsTotal = 0
        knownLock.unlock()
        center.removeAllPendingNotificationRequests()
        center.removeAllDeliveredNotifications()
        onDeviceToken = nil
        DispatchQueue.main.async {
            self.armTask?.cancel()
            self.armedIds = nil
        }
    }

    // MARK: - Reminder actions

    static let reminderCategory = "SANDY_REMINDER"
    /// userInfo keys the buttons read back.
    static let reminderIdKey = "reminder_id"
    static let reminderRecurrenceKey = "reminder_recurrence"
    /// «Remind me later» from the lock screen; matches the backend default.
    static let snoozeMinutes = 10

    /// Titles are baked in at registration, so this reruns on language change.
    func registerReminderCategory() {
        let lang = AppLocale.lang
        let snooze = UNNotificationAction(
            identifier: ReminderNotificationAction.snooze.rawValue,
            title: translate(lang, "blocks.notif.snooze"),
            options: [])
        let done = UNNotificationAction(
            identifier: ReminderNotificationAction.done.rawValue,
            title: translate(lang, "blocks.notif.done"),
            options: [])
        let remove = UNNotificationAction(
            identifier: ReminderNotificationAction.delete.rawValue,
            title: translate(lang, "blocks.notif.delete"),
            options: [.destructive])
        center.setNotificationCategories([
            UNNotificationCategory(identifier: Self.reminderCategory,
                                   actions: [snooze, done, remove],
                                   intentIdentifiers: [],
                                   options: [])
        ])
    }

    /// Backend first, then re-arm or leave cancelled, then tell an open reminders screen to refetch.
    /// On failure the next reminders load rebuilds notifications from the server. A repeat
    /// keeps its own repeating notification through «later» and «done»; a server push is
    /// answered the same way, its local notification being `reminder.<id>`.
    func perform(_ action: ReminderNotificationAction,
                 reminderId: String,
                 notification: UNNotificationRequest,
                 completion: @escaping () -> Void) {
        let content = notification.content
        let recurrence = content.userInfo[Self.reminderRecurrenceKey] as? String ?? ""
        let alarm = content.userInfo[Self.alarmKey] as? String == "1"
        let breaksFocus = content.userInfo[Self.focusKey] as? String == "1"
        let notifId = "reminder." + reminderId
        center.removeDeliveredNotifications(withIdentifiers: [Self.baseId(notification.identifier), notifId])
        if recurrence.isEmpty || action == .delete {
            center.removePendingNotificationRequests(withIdentifiers: [notifId])
        }

        // ObservableObject: ننفّذ ع الخيط الرئيسي.
        Task { @MainActor [weak self] in
            guard let self else { completion(); return }
            let api = self.client()
            do {
                switch action {
                case .snooze:
                    // The row that rings: a one-off itself, a repeat a one-time copy (the series stays).
                    let rang = ScheduleItem(id: reminderId, kind: "reminder", text: content.body, fireAt: "",
                                            recurrence: recurrence, status: "pending",
                                            payload: alarm ? ["important": .bool(true),
                                                              "break_focus": .bool(breaksFocus)] : nil)
                    let ring = SchedulesStore.snoozed(rang, minutes: Self.snoozeMinutes)
                    // Ringing first: on a weak network the app may be suspended before the
                    // server answers, and the outbox sends the change on the next chance.
                    self.schedule(id: "reminder." + ring.id, title: content.title, body: content.body,
                                  at: NotificationManager.parseISO(ring.fireAt) ?? Date(),
                                  category: Self.reminderCategory,
                                  userInfo: [Self.reminderIdKey: ring.id, Self.reminderRecurrenceKey: ""],
                                  alarm: alarm, breaksFocus: breaksFocus)
                    SchedulesStore.bannerSnoozed(ring, userId: api.currentUserId)
                    try await api.snoozeSchedule(id: reminderId, minutes: Self.snoozeMinutes, at: ring.fireAt,
                                                 copyId: ring.id == reminderId ? nil : ring.id)
                case .done:
                    // A repeating one keeps its repeating notification; a one-off is closed.
                    if recurrence.isEmpty {
                        SchedulesStore.bannerRemoved(id: reminderId, userId: api.currentUserId)
                        try await api.updateSchedule(id: reminderId, status: "cancelled")
                    } else {
                        // Only this ring is over: it comes off her face.
                        try await api.seenSchedule(id: reminderId)
                    }
                case .delete:
                    SchedulesStore.bannerRemoved(id: reminderId, userId: api.currentUserId)
                    try await api.deleteSchedule(id: reminderId)
                }
                self.remindersChanged &+= 1
            } catch {
                Logger(subsystem: Bundle.main.bundleIdentifier ?? "SandyApp",
                       category: "reminders")
                    .error("reminder action failed: \(error.localizedDescription, privacy: .public)")
            }
            completion()
        }
    }

    // Stored state of the nudges (the extension in NotificationManager+Nudges.swift reads it).
    /// What the morning and evening nudges talk about, from the stores.
    var openTasks = 0
    var habitsLeft: [String] = []
    var habitsTotal = 0
    var signedIn = false
    /// The last items `sync` saw per prefix.
    var knownItems: [String: [NotificationItem]] = [:]
    let knownLock = NSLock()
}
