import Foundation

/// This week's focus, worked out only from the sessions the server sent (`getFocusHistory`):
/// the minutes of every session begun this week. A session under a
/// minute is a start that didn't happen, so it counts nowhere (owner, 14 Dec), and one whose
/// start does not read counts nowhere either.
struct FocusWeek: Equatable {
    let minutes: Int

    static func make(_ sessions: [FocusSession], now: Date = Date(), calendar: Calendar = .current) -> FocusWeek {
        guard let week = calendar.dateInterval(of: .weekOfYear, for: now) else {
            return FocusWeek(minutes: 0)
        }
        var minutes = 0
        for session in sessions where session.minutes >= 1 {
            // Not `week.contains`: it holds the next week's first instant too.
            guard let at = NotificationManager.parseISO(session.startedAt), at >= week.start, at < week.end
            else { continue }
            minutes += session.minutes
        }
        return FocusWeek(minutes: minutes)
    }
}
