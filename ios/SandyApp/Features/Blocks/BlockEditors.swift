import SwiftUI

// The small parts the detail card (`BlockDetailCard`) and the rows share.

/// Seven round toggles, Sunday first; none on means every day.
struct WeekdayPicker: View {
    @Binding var days: Set<Int>

    private var calendar: Calendar {
        var cal = Calendar(identifier: .gregorian)
        cal.locale = AppLocale.current
        return cal
    }
    private var symbols: [String] { calendar.veryShortWeekdaySymbols }

    var body: some View {
        HStack(spacing: 6) {
            ForEach(1...7, id: \.self) { day in
                let on = days.contains(day)
                Button {
                    Haptics.play(.selection)
                    withAnimation(Animation.snappy(duration: 0.2).reduced) {
                        if on { days.remove(day) } else { days.insert(day) }
                    }
                } label: {
                    Text(symbols[day - 1])
                        .scaledFont(14, weight: .semibold, design: .rounded)
                        .frame(width: 36, height: 36)
                        .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                        .background(Circle().fill(on ? Theme.Colors.accent : Theme.Colors.surface.opacity(0.6)))
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(calendar.weekdaySymbols[day - 1])
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .frame(maxWidth: .infinity)
    }
}

/// How a reminder rings: a plain banner, or an alarm that may pass a Focus.
struct ReminderAlarm: Equatable {
    var on = false
    /// Through a Focus and quiet hours; off unless chosen for this alarm.
    var breaksFocus = false

    init() {}

    init(_ item: ScheduleItem) {
        on = item.isAlarm
        breaksFocus = item.breaksFocus
    }
}

enum EditTimes {
    /// The next whole hour at least half an hour away: a sensible first guess.
    static func nextRoundHour(from now: Date = Date()) -> Date {
        let cal = Calendar.current
        let later = now.addingTimeInterval(30 * 60)
        let hour = cal.dateInterval(of: .hour, for: later)?.start ?? later
        return hour.addingTimeInterval(3600)
    }

    /// The picker's name for a stored RRULE ("FREQ=WEEKLY" → "weekly").
    static func repeatName(_ rule: String?) -> String {
        let r = (rule ?? "").uppercased()
        for name in ["daily", "weekly", "monthly", "yearly"] where r.contains("FREQ=" + name.uppercased()) {
            return name
        }
        return ""
    }

    private static let dayCodes = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"]

    /// The weekdays a weekly rule names (1 = Sunday … 7 = Saturday); none for any other.
    static func weekdays(_ rule: String?) -> Set<Int> {
        guard repeatName(rule) == "weekly",
              let list = (rule ?? "").uppercased().components(separatedBy: "BYDAY=").dropFirst().first
        else { return [] }
        return Set(list.prefix(while: { $0 != ";" }).split(separator: ",").compactMap { code in
            dayCodes.firstIndex(of: String(code)).map { $0 + 1 }
        })
    }

    /// Every week on these days, as the server keeps it.
    static func weeklyRule(on days: Set<Int>) -> String {
        "FREQ=WEEKLY;BYDAY=" + days.sorted().map { dayCodes[$0 - 1] }.joined(separator: ",")
    }

    /// `time`, or the first of `days` after it at the same clock.
    static func first(on days: Set<Int>, from time: Date) -> Date {
        let cal = Calendar.current
        return (0..<7).compactMap { cal.date(byAdding: .day, value: $0, to: time) }
            .first { days.contains(cal.component(.weekday, from: $0)) } ?? time
    }

    /// "18:30" as today at that time.
    static func clock(_ text: String?) -> Date? {
        let parts = (text ?? "").split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2 else { return nil }
        return Calendar.current.date(bySettingHour: parts[0], minute: parts[1], second: 0, of: Date())
    }

    static func clockText(_ date: Date) -> String {
        let c = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    /// Today at `hour`, or tomorrow when that has passed.
    static func next(hour: Int, now: Date = Date()) -> Date {
        let cal = Calendar.current
        let today = cal.date(bySettingHour: hour, minute: 0, second: 0, of: now) ?? now
        return today > now ? today : cal.date(byAdding: .day, value: 1, to: today) ?? today
    }

    static func tomorrow(hour: Int, now: Date = Date()) -> Date {
        let cal = Calendar.current
        let day = cal.date(byAdding: .day, value: 1, to: now) ?? now
        return cal.date(bySettingHour: hour, minute: 0, second: 0, of: day) ?? day
    }
}

/// A habit's days and time in a few words («أحد، ثلاثاء · ٦:٣٠ م»); nil for every day, no time.
enum HabitPlan {
    @MainActor
    static func text(_ habit: ListItem, lang: LanguageManager) -> String? {
        var parts: [String] = []
        if !habit.habitDays.isEmpty {
            var cal = Calendar(identifier: .gregorian)
            cal.locale = AppLocale.current
            let names = cal.shortWeekdaySymbols
            parts.append(habit.habitDays.sorted().compactMap { (1...7).contains($0) ? names[$0 - 1] : nil }
                .joined(separator: lang.s("common.listSeparator")))
        }
        if let at = EditTimes.clock(habit.habitTime) {
            parts.append(at.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current)))
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}

/// The expense categories, with their icons; the server keeps the name.
enum ExpenseCategory {
    static let all: [(name: String, icon: String)] = [
        ("food", "fork.knife"), ("transport", "car.fill"), ("shopping", "bag.fill"),
        ("bills", "doc.text.fill"), ("fun", "gamecontroller.fill"), ("health", "cross.case.fill"),
        ("other", "square.grid.2x2.fill"),
    ]

    static func icon(_ name: String) -> String {
        all.first { $0.name == name }?.icon ?? "square.grid.2x2.fill"
    }
}

struct CategoryPicker: View {
    @EnvironmentObject var lang: LanguageManager
    @Binding var selection: String

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                // "" first: automatic, the server picks it from the words.
                ForEach([(name: "", icon: "sparkles")] + ExpenseCategory.all, id: \.name) { cat in
                    let on = selection == cat.name
                    Button { selection = cat.name } label: {
                        Label(lang.s("blocks.cat." + cat.name), systemImage: cat.icon)
                            .font(Theme.Typography.caption)
                            .padding(.horizontal, Theme.Spacing.md)
                            .padding(.vertical, 7)
                            .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                            .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface.opacity(0.6)))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }
}
