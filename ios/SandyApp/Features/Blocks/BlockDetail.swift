import SwiftUI

// One detail card for a list item, a reminder and a log row (it took the place of three stock
// forms on 14 Dec). Opened on a row it is a bubble (`.bubble`): every change is kept as it is
// made, and closing it offers one «تراجع» for all of them. Opened to add a row it is a bottom
// sheet (typing), and nothing is kept until «ضيف».

/// The row the card is about.
enum BlockSubject {
    case item(ListItem, isHabit: Bool, hasNotes: Bool)
    case reminder(ScheduleItem, allowRepeat: Bool)
    case entry(LogEntry)
}

/// Everything the card edits, for any of the three.
struct BlockDraft: Equatable {
    var text = ""
    /// A task's due, a reminder's ring, a log row's time; nil = a task with no time.
    var time: Date?
    var repeatRule = ""
    var important = false
    var days: Set<Int> = []
    /// A habit's daily reminder time; nil = none.
    var habitTime: Date?
    var notes = ""
    var alarm = ReminderAlarm()
    var amount = ""
    /// What a new expense is paid in; nil is his own.
    var currency: String?
    var category = ""
    var kind = "note"

    var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// A log row's amount, only for an expense; digits in either script (`Digits`).
    var expenseAmount: Double? { kind == "expense" ? Digits.number(amount) : nil }
    @MainActor var expenseCurrency: String? {
        guard kind == "expense" else { return nil }
        let mine = LifeStatsStore.shared.stats.currency ?? ""
        return currency ?? (mine.isEmpty ? nil : mine)
    }
    /// An amount with no currency is not saved: he has not chosen his own, nor one here. With his
    /// own not read from the server yet, the server is the one to say.
    @MainActor var needsCurrency: Bool {
        expenseAmount != nil && currency == nil && LifeStatsStore.shared.stats.currency?.isEmpty == true
    }
    /// "" is automatic: the server picks it from the words.
    var expenseCategory: String? { kind == "expense" && !category.isEmpty ? category : nil }

    init() {}

    /// A new row's card starting with what he already typed in the add bar.
    init(text: String) { self.text = text }

    init(_ subject: BlockSubject) {
        switch subject {
        case .item(let item, _, _):
            text = item.text
            time = NotificationManager.parseISOOrDay(item.due ?? "")
            repeatRule = item.repeatRule ?? ""
            important = item.priority == "high"
            days = Set(item.habitDays)
            habitTime = EditTimes.clock(item.habitTime)
            notes = item.notes ?? ""
        case .reminder(let item, _):
            text = item.text
            time = NotificationManager.parseISO(item.fireAt)
            repeatRule = EditTimes.repeatName(item.recurrence)
            days = EditTimes.weekdays(item.recurrence)
            alarm = ReminderAlarm(item)
        case .entry(let entry):
            kind = entry.kind
            text = entry.text
            time = NotificationManager.parseISO(entry.at ?? "")
            if case .string(let picked)? = entry.data?["category"] { category = picked }
            amount = entry.amount.map {
                $0.formatted(.number.precision(.fractionLength(0...2)).grouping(.never)
                    .locale(Locale(identifier: "en_US_POSIX")))
            } ?? ""
        }
    }

    /// What a list store's add and update take.
    func itemDraft(isHabit: Bool, hasNotes: Bool) -> ItemDraft {
        if isHabit {
            return ItemDraft(text: trimmed, due: nil, important: important, repeatRule: nil,
                             days: days.sorted(), time: habitTime.map(EditTimes.clockText))
        }
        return ItemDraft(text: trimmed, due: time, important: important,
                         repeatRule: time != nil && !repeatRule.isEmpty ? repeatRule : nil,
                         notes: hasNotes ? notes : nil)
    }

    /// When a weekly reminder on days he picked first rings: the first of them. Nil for any other.
    var firstRing: Date? {
        repeatRule == "weekly" && !days.isEmpty ? EditTimes.first(on: days, from: time ?? Date()) : nil
    }

    /// What a reminder store's add and update take; no time chosen is now.
    var reminderEdit: SchedulesStore.Edit {
        if let firstRing {
            return SchedulesStore.Edit(text: trimmed, at: firstRing,
                                       recurrence: EditTimes.weeklyRule(on: days), alarm: alarm)
        }
        return SchedulesStore.Edit(text: trimmed, at: time ?? Date(),
                            recurrence: repeatRule.isEmpty ? nil : repeatRule, alarm: alarm)
    }
}

/// The blank rows a new card starts from: nothing is made until «ضيف».
extension ListItem {
    static func blank(list: String) -> ListItem {
        ListItem(id: "", list: list, text: "", done: false, due: nil, priority: nil, data: nil)
    }
}

extension ScheduleItem {
    static func blank(kind: String) -> ScheduleItem {
        ScheduleItem(id: "", kind: kind, text: "",
                     fireAt: ISO8601DateFormatter().string(from: EditTimes.nextRoundHour()))
    }
}

extension LogEntry {
    static func blank(kind: String) -> LogEntry {
        LogEntry(id: "", kind: kind, text: "", at: ISO8601DateFormatter().string(from: Date()))
    }
}

/// A new row's card as a bottom sheet: typing needs the room and the keyboard.
struct BlockAddSheet<Card: View>: View {
    @ViewBuilder let card: () -> Card

    var body: some View {
        ScrollView {
            card()
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.vertical, Theme.Spacing.xl)
        }
        .scrollDismissesKeyboard(.interactively)
        .sheetLook()
        .presentationDetents([.medium, .large])
    }
}

/// A time said the way he says it: «اليوم ٩:٠٠ م، بعد ٢٣ دقيقة», «Tomorrow 9:00 AM, in 14 hours».
enum TimeWords {
    @MainActor
    static func text(_ date: Date, now: Date = Date(), lang: LanguageManager = .shared) -> String {
        let clock = date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
        let at = day(date, now: now, lang: lang) + " " + clock
        guard let away = away(date, now: now, lang: lang) else { return at }
        return at + lang.s("common.listSeparator") + away
    }

    /// «اليوم», «بكرا», the weekday inside the week, else the date.
    @MainActor
    static func day(_ date: Date, now: Date = Date(), lang: LanguageManager = .shared) -> String {
        let cal = Calendar.current
        if cal.isDate(date, inSameDayAs: now) {
            return lang.s("blocks.detail.today")
        } else if let next = cal.date(byAdding: .day, value: 1, to: now), cal.isDate(date, inSameDayAs: next) {
            return lang.s("blocks.detail.tomorrow")
        } else if let last = cal.date(byAdding: .day, value: -1, to: now), cal.isDate(date, inSameDayAs: last) {
            return lang.s("blocks.detail.yesterday")
        } else if abs(date.timeIntervalSince(now)) < 6 * 86_400 {
            return date.formatted(Date.FormatStyle().weekday(.wide).locale(AppLocale.current))
        }
        return date.formatted(Date.FormatStyle().day().month(.abbreviated).locale(AppLocale.current))
    }

    /// «بعد ٢٣ دقيقة» / «من ساعتين» / «هلأ»; nil past a week, where the date says enough.
    @MainActor
    static func away(_ date: Date, now: Date = Date(), lang: LanguageManager = .shared) -> String? {
        let seconds = date.timeIntervalSince(now)
        let gap = abs(seconds)
        guard gap < 7 * 86_400 else { return nil }
        if gap < 60 { return lang.s("blocks.detail.now") }
        let minutes = Int(gap / 60)
        let (n, unit) = minutes < 60 ? (minutes, "minute")
                      : minutes < 24 * 60 ? (minutes / 60, "hour") : (minutes / (24 * 60), "day")
        let span = n == 1 ? lang.s("blocks.detail.one." + unit) : TaskFormat.span(n, unit, in: lang.lang)
        return String(format: lang.s(seconds > 0 ? "blocks.detail.in" : "blocks.detail.ago"), span)
    }
}

/// What the chat is opened with from elsewhere: words for its field («احكيلها» on a detail card), a
/// line that goes at once (the ask bar on Today), or a conversation to open (a result on Today).
@MainActor
final class ChatPrefill: ObservableObject {
    static let shared = ChatPrefill()
    @Published var text: String?
    @Published var line: String?
    @Published var conversation: String?

    func say(_ words: String) {
        line = words
        DeepLinkRouter.shared.ask(.chat)
    }

    func open(_ words: String) {
        text = words
        DeepLinkRouter.shared.ask(.chat)
    }

    func openConversation(_ id: String) {
        conversation = id
        DeepLinkRouter.shared.ask(.chat)
    }
}
