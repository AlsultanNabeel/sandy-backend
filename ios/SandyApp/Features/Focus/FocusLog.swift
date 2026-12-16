import Foundation

/// Past focus sessions, worked out only from the sessions the server sent (`getFocusHistory`):
/// grouped by the day, week or month they began, newest group first and newest session first in
/// each. A session under a minute is a start that didn't happen, and one whose start does not
/// read has no day, so neither shows.
struct FocusLog {
    struct Entry: Identifiable {
        let id: UUID
        let label: String
        let minutes: Int
        let completed: Bool
        let at: Date
    }

    /// How the past-sessions page groups them (owner, 16 Dec: «تقسيم مرتب»).
    enum Grouping: String, CaseIterable, Identifiable {
        case day, week, month
        var id: String { rawValue }
    }

    struct Group: Identifiable {
        /// The day, the week's first day or the month's first day.
        let start: Date
        let minutes: Int
        let entries: [Entry]
        var id: Date { start }
        /// Kept for the day groups' callers.
        var day: Date { start }
    }

    typealias Day = Group

    static let dayLimit = 7

    static func groups(_ sessions: [FocusSession], by grouping: Grouping,
                       calendar: Calendar = .current, limit: Int = .max) -> [Group] {
        var byStart: [Date: [Entry]] = [:]
        for session in sessions where session.minutes >= 1 {
            guard let at = NotificationManager.parseISO(session.startedAt),
                  let start = start(of: at, by: grouping, calendar: calendar) else { continue }
            let entry = Entry(id: session.id, label: session.label, minutes: session.minutes,
                              completed: session.completed, at: at)
            byStart[start, default: []].append(entry)
        }
        return byStart.keys.sorted(by: >).prefix(max(limit, 0)).map { start in
            let entries = (byStart[start] ?? []).sorted { $0.at > $1.at }
            return Group(start: start, minutes: entries.reduce(0) { $0 + $1.minutes }, entries: entries)
        }
    }

    static func days(_ sessions: [FocusSession], calendar: Calendar = .current, limit: Int = dayLimit) -> [Day] {
        groups(sessions, by: .day, calendar: calendar, limit: limit)
    }

    static func start(of date: Date, by grouping: Grouping, calendar: Calendar) -> Date? {
        switch grouping {
        case .day: return calendar.startOfDay(for: date)
        case .week: return calendar.dateInterval(of: .weekOfYear, for: date)?.start
        case .month: return calendar.dateInterval(of: .month, for: date)?.start
        }
    }
}
