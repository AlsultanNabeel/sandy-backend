import Charts
import SwiftUI

/// This week's focus, worked out only from the sessions the server sent (`getFocusHistory`):
/// the minutes of every session begun this week, how many were finished, and the minutes of
/// each of its seven days. A session whose start does not read counts nowhere.
struct FocusWeek: Equatable {
    struct Day: Equatable {
        let start: Date
        let minutes: Int
    }

    let minutes: Int
    let done: Int
    /// Seven days from the week's first, in the calendar's order.
    let days: [Day]

    static func make(_ sessions: [FocusSession], now: Date = Date(), calendar: Calendar = .current) -> FocusWeek {
        guard let week = calendar.dateInterval(of: .weekOfYear, for: now) else {
            return FocusWeek(minutes: 0, done: 0, days: [])
        }
        let starts = (0..<7).compactMap { calendar.date(byAdding: .day, value: $0, to: week.start) }
        var perDay = [Int](repeating: 0, count: starts.count)
        var minutes = 0
        var done = 0
        for session in sessions {
            // Not `week.contains`: it holds the next week's first instant too.
            guard let at = NotificationManager.parseISO(session.startedAt), at >= week.start, at < week.end,
                  let day = starts.lastIndex(where: { $0 <= at }) else { continue }
            perDay[day] += session.minutes
            minutes += session.minutes
            if session.completed { done += 1 }
        }
        return FocusWeek(minutes: minutes, done: done,
                         days: zip(starts, perDay).map { Day(start: $0, minutes: $1) })
    }
}

/// The week at the top of the stats: two numbers and a bar per day (only when there is a minute).
struct FocusWeekSummary: View {
    @EnvironmentObject var lang: LanguageManager
    @ScaledMetric(relativeTo: .body) private var chartHeight: CGFloat = 120
    let week: FocusWeek

    var body: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                Text(lang.s("focus.stats.week"))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .accessibilityAddTraits(.isHeader)
                HStack(alignment: .top, spacing: Theme.Spacing.lg) {
                    figure(week.minutes, "focus.stats.weekMinutes")
                    figure(week.done, "focus.stats.weekDone")
                    Spacer(minLength: 0)
                }
                if week.minutes > 0 { chart }
            }
        }
    }

    private func figure(_ value: Int, _ key: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: AppLocale.number(value))
                .font(Theme.Typography.title)
                .foregroundColor(Theme.Colors.accent)
                .monospacedDigit()
            Text(lang.s(key))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s(key))
        .accessibilityValue(AppLocale.number(value))
    }

    /// In Arabic the days run from the right, as he reads.
    private var chart: some View {
        var calendar = Calendar.current
        calendar.locale = AppLocale.current
        let short = calendar.shortStandaloneWeekdaySymbols
        let full = calendar.standaloneWeekdaySymbols
        let label = { (day: FocusWeek.Day) in short[calendar.component(.weekday, from: day.start) - 1] }
        let name = { (day: FocusWeek.Day) in full[calendar.component(.weekday, from: day.start) - 1] }
        let order = week.days.map(label)
        return Chart(Array(week.days.enumerated()), id: \.offset) { _, day in
            BarMark(x: .value(lang.s("focus.stats.week"), label(day)),
                    y: .value(lang.s("focus.stats.min"), day.minutes))
                .foregroundStyle(Theme.Colors.accent.gradient)
                .cornerRadius(4)
        }
        .chartXScale(domain: lang.lang.layoutDirection == .rightToLeft ? order.reversed() : order)
        .chartYAxis(.hidden)
        .frame(height: chartHeight)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("focus.stats.weekChart"))
        .accessibilityValue(week.days.map { "\(name($0)) \(AppLocale.number($0.minutes)) \(lang.s("focus.stats.min"))" }
            .joined(separator: lang.s("common.listSeparator")))
    }
}
