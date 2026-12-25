import Foundation
import UserNotifications

extension NotificationManager {
    // MARK: - Focus

    private static let focusPrefix = "focus."

    /// Rings of a focus session are still to come.
    func hasFocusPending() async -> Bool {
        await withCheckedContinuation { done in
            center.getPendingNotificationRequests { reqs in
                done.resume(returning: reqs.contains { $0.identifier.hasPrefix(Self.focusPrefix) })
            }
        }
    }

    /// A running session's changes of phase, each rung at its time, so a locked phone hears
    /// the break, the next round and the end; nil clears them (the session ended).
    func scheduleFocus(_ plan: FocusPlan?) {
        center.getPendingNotificationRequests { [weak self] reqs in
            guard let self else { return }
            self.center.removePendingNotificationRequests(
                withIdentifiers: reqs.map(\.identifier).filter { $0.hasPrefix(Self.focusPrefix) })
            guard let plan, self.isSignedIn else { return }
            let lang = AppLocale.lang
            for (i, phase) in plan.phases.enumerated() {
                let next = i + 1 < plan.phases.count ? plan.phases[i + 1] : nil
                let key = next.map { $0.isBreak ? "focus.notif.break" : "focus.notif.focus" } ?? "focus.notif.done"
                self.schedule(id: Self.focusPrefix + String(i), title: translate(lang, "focus.notif.title"),
                              body: translate(lang, key), at: phase.endsAt)
            }
        }
    }

    // MARK: - Alarms

    static let alarmKey = "alarm"
    static let focusKey = "alarm_focus"
    /// A bundled ringing tone (under 30 seconds, the system's limit for a notification sound).
    static let alarmSound = UNNotificationSoundName("sandy_alarm.caf")
    static let alarmAgainCount = 2
    static let alarmAgainMinutes = 2
    static let againSuffix = ".again"

    /// The alarm a follow-up ring belongs to.
    static func baseId(_ id: String) -> String {
        guard let r = id.range(of: againSuffix) else { return id }
        return String(id[..<r.lowerBound])
    }

    func clearAgain(_ id: String) {
        let base = Self.baseId(id)
        let ids = (1...Self.alarmAgainCount).map { base + Self.againSuffix + String($0) }
        center.removePendingNotificationRequests(withIdentifiers: ids)
        center.removeDeliveredNotifications(withIdentifiers: ids + [base])
    }

    /// Sound, unless it rings inside the user's quiet hours: then it arrives silently
    /// (no sound, the screen stays dark) and waits in Notification Center.
    static func applyQuiet(_ content: UNMutableNotificationContent, at date: Date?) {
        if let date, NotificationPrefs.current.isQuiet(date) {
            content.sound = nil
            content.interruptionLevel = .passive
        } else {
            content.sound = .default
        }
    }

    /// متسامح: بمنطقة زمنية، بكسور ثانية، أو بدون. المحلّلات مبنية مرّة (غالية، وآمنة بين الخيوط).
    private static let isoFrac: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()
    private static let isoPlain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()
    /// بدون منطقة زمنية — بالتوقيت المحلي.
    private static let isoNoTZ: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f
    }()

    static func parseISO(_ s: String?) -> Date? {
        guard let s, !s.isEmpty else { return nil }
        if let kept = parsed.object(forKey: s as NSString) { return kept as Date }
        if let date = isoFrac.date(from: s) ?? isoPlain.date(from: s) {
            parsed.setObject(date as NSDate, forKey: s as NSString)
            return date
        }
        // In the phone's own zone, which can change: never kept.
        return isoNoTZ.date(from: s)
    }

    /// Times read already: a row reads its own twice each time it scrolls on screen, and a screen
    /// of the log reads all of them again at every change.
    private static let parsed: NSCache<NSString, NSDate> = {
        let cache = NSCache<NSString, NSDate>()
        cache.countLimit = 2000
        return cache
    }()

    /// تاريخ بلا وقت — بالتوقيت المحلي.
    private static let isoDayOnly: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone.current
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    /// مثل `parseISO` بس بيقبل كمان تاريخ بلا وقت.
    static func parseISOOrDay(_ s: String) -> Date? {
        if s.isEmpty { return nil }
        return parseISO(s) ?? isoDayOnly.date(from: s)
    }
}
