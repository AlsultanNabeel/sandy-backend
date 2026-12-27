import Foundation
import UserNotifications
#if canImport(UIKit)
import UIKit
#endif

struct NotificationItem {
    let id: String
    let title: String
    let body: String
    let date: Date
    /// From the reminder's RRULE. `.none` rings once.
    var repeats: NotificationRepeat = .none
    /// Action category (banner buttons); nil = plain notification.
    var category: String?
    /// What the buttons need to act without the app running (reminder id + rule).
    var userInfo: [String: String] = [:]
    /// Rings like an alarm: its own long sound, and again if unanswered.
    var alarm = false
    /// The alarm passes a Focus and quiet hours (chosen per alarm).
    var breaksFocus = false
}

/// Repeats one calendar trigger can express; anything else rings once and the
/// server moves it forward on the next load.
enum NotificationRepeat {
    case none, daily, weekly, monthly

    init(rrule: String) {
        var parts: [String: String] = [:]
        let body = rrule.uppercased().replacingOccurrences(of: "RRULE:", with: "")
        for pair in body.split(separator: ";") {
            let kv = pair.split(separator: "=", maxSplits: 1).map(String.init)
            if kv.count == 2 { parts[kv[0]] = kv[1] }
        }
        // Daily, one weekday, or one day a month. "Every 2 days" or "Mon and Wed" cannot, nor one
        // that ends (a trigger rings for ever), the month's last day, or two times in a day.
        if let n = parts["INTERVAL"], n != "1" { self = .none; return }
        let ends = parts["COUNT"] != nil || parts["UNTIL"] != nil
        let manyTimes = ["BYHOUR", "BYMINUTE"].contains { parts[$0]?.contains(",") == true }
        let day = parts["BYMONTHDAY"].map { Int($0) ?? 0 } ?? 1
        guard !ends, !manyTimes, day > 0, parts["BYMONTH"] == nil, parts["BYSETPOS"] == nil else {
            self = .none
            return
        }
        let days = parts["BYDAY"].map { $0.split(separator: ",").count } ?? 0
        switch parts["FREQ"] {
        case "DAILY" where days == 0 && parts["BYMONTHDAY"] == nil:   self = .daily
        case "WEEKLY" where days <= 1:  self = .weekly
        // A month's last days (the 29th on) carry the days they may fall on: no one trigger does.
        case "MONTHLY" where days == 0 && parts["BYSETPOS"] == nil: self = .monthly
        default:                        self = .none
        }
    }
}

/// What the manager asks of the system's notification center; tests hand it one that only
/// records.
protocol NotificationScheduler: AnyObject {
    var delegate: UNUserNotificationCenterDelegate? { get set }
    func add(_ request: UNNotificationRequest, withCompletionHandler completionHandler: ((Error?) -> Void)?)
    func getPendingNotificationRequests(completionHandler: @escaping ([UNNotificationRequest]) -> Void)
    func removePendingNotificationRequests(withIdentifiers identifiers: [String])
    func removeDeliveredNotifications(withIdentifiers identifiers: [String])
    func removeAllPendingNotificationRequests()
    func removeAllDeliveredNotifications()
    func setNotificationCategories(_ categories: Set<UNNotificationCategory>)
    /// The user lets the app notify (allowed, provisional or ephemeral).
    func notificationsAllowed(_ done: @escaping (Bool) -> Void)
}

extension UNUserNotificationCenter: NotificationScheduler {
    func notificationsAllowed(_ done: @escaping (Bool) -> Void) {
        getNotificationSettings { settings in
            done([.authorized, .provisional, .ephemeral].contains(settings.authorizationStatus))
        }
    }
}

enum NotifRoute: String, Identifiable {
    case reminders, tasks, future, dailyNudge, insights, scheduledTasks, suggestions, connections
    var id: String { rawValue }
}

/// القيمة الخام هي هوية الإجراء عند النظام.
enum ReminderNotificationAction: String {
    case snooze = "SANDY_REMINDER_SNOOZE"
    case done   = "SANDY_REMINDER_DONE"
    case delete = "SANDY_REMINDER_DELETE"
}
