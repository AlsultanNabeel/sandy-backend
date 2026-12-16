import Foundation

/// Past sessions on the Focus page, worked out only from the sessions the server sent
/// (`getFocusHistory`): grouped by the day they began, newest day first and newest session first
/// in each day. A session under a minute is a start that didn't happen, and one whose start does
/// not read has no day, so neither shows. At most `dayLimit` days, so the page stays short.
struct FocusLog {
    struct Entry: Identifiable {
        let id: UUID
        let label: String
        let minutes: Int
        let completed: Bool
        let at: Date
    }

    struct Day: Identifiable {
        let day: Date
        let minutes: Int
        let entries: [Entry]
        var id: Date { day }
    }

    static let dayLimit = 7

    static func days(_ sessions: [FocusSession], calendar: Calendar = .current, limit: Int = dayLimit) -> [Day] {
        var byDay: [Date: [Entry]] = [:]
        for session in sessions where session.minutes >= 1 {
            guard let at = NotificationManager.parseISO(session.startedAt) else { continue }
            let entry = Entry(id: session.id, label: session.label, minutes: session.minutes,
                              completed: session.completed, at: at)
            byDay[calendar.startOfDay(for: at), default: []].append(entry)
        }
        return byDay.keys.sorted(by: >).prefix(max(limit, 0)).map { day in
            let entries = (byDay[day] ?? []).sorted { $0.at > $1.at }
            return Day(day: day, minutes: entries.reduce(0) { $0 + $1.minutes }, entries: entries)
        }
    }
}
