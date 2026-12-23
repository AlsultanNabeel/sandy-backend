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
    var category = ""
    var kind = "note"

    var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// A log row's amount, only for an expense; digits in either script (`Digits`).
    var expenseAmount: Double? { kind == "expense" ? Digits.number(amount) : nil }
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

    /// What a reminder store's update takes; no time chosen is now.
    var reminderEdit: SchedulesStore.Edit {
        SchedulesStore.Edit(text: trimmed, at: time ?? Date(),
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
            card().padding(Theme.Spacing.lg)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Theme.Colors.card.ignoresSafeArea())
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }
}

/// A time said the way he says it: «اليوم ٩:٠٠ م، بعد ٢٣ دقيقة», «Tomorrow 9:00 AM, in 14 hours».
enum TimeWords {
    @MainActor
    static func text(_ date: Date, now: Date = Date(), lang: LanguageManager = .shared) -> String {
        let cal = Calendar.current
        let clock = date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
        let day: String
        if cal.isDate(date, inSameDayAs: now) {
            day = lang.s("blocks.detail.today")
        } else if let next = cal.date(byAdding: .day, value: 1, to: now), cal.isDate(date, inSameDayAs: next) {
            day = lang.s("blocks.detail.tomorrow")
        } else if let last = cal.date(byAdding: .day, value: -1, to: now), cal.isDate(date, inSameDayAs: last) {
            day = lang.s("blocks.detail.yesterday")
        } else if abs(date.timeIntervalSince(now)) < 6 * 86_400 {
            day = date.formatted(Date.FormatStyle().weekday(.wide).locale(AppLocale.current))
        } else {
            day = date.formatted(Date.FormatStyle().day().month(.abbreviated).locale(AppLocale.current))
        }
        let at = day + " " + clock
        guard let away = away(date, now: now, lang: lang) else { return at }
        return at + lang.s("common.listSeparator") + away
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

struct BlockDetailCard: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    let subject: BlockSubject
    /// The list or screen it belongs to, said at the top.
    let title: String
    /// A new row (the add sheet): kept only on «ضيف».
    let isNew: Bool
    /// Log kinds he may pick for a new log row.
    var logKinds: [BlockKind] = []
    let save: (BlockDraft) -> Void
    var delete: (() -> Void)?
    let dismiss: () -> Void

    @State private var draft: BlockDraft
    /// What was there when the card opened, for the one «تراجع» when it closes.
    private let original: BlockDraft
    @State private var lastSaved: BlockDraft
    @State private var deleted = false
    @State private var exactTime = false
    @FocusState private var titleFocused: Bool

    init(subject: BlockSubject, title: String, isNew: Bool = false, draft: BlockDraft? = nil,
         logKinds: [BlockKind] = [], save: @escaping (BlockDraft) -> Void,
         delete: (() -> Void)? = nil, dismiss: @escaping () -> Void) {
        self.subject = subject
        self.title = title
        self.isNew = isNew
        self.logKinds = logKinds
        self.save = save
        self.delete = delete
        self.dismiss = dismiss
        let start = draft ?? BlockDraft(subject)
        original = start
        _draft = State(initialValue: start)
        _lastSaved = State(initialValue: start)
    }

    // MARK: What the subject is

    private var isHabit: Bool { if case .item(_, true, _) = subject { return true }; return false }
    private var hasNotes: Bool { if case .item(_, _, true) = subject { return true }; return false }
    private var isReminder: Bool { if case .reminder = subject { return true }; return false }
    private var isEntry: Bool { if case .entry = subject { return true }; return false }
    private var allowRepeat: Bool {
        switch subject {
        case .item(_, let habit, _): return !habit
        case .reminder(_, let allow): return allow
        case .entry: return false
        }
    }

    private var repeatChoices: [String] {
        isReminder ? ["", "daily", "weekly", "monthly", "yearly"] : ["", "daily", "weekly", "monthly"]
    }

    private var icon: (symbol: String, color: Color) {
        switch subject {
        case .item(let item, _, _):
            let k = kinds.kind(item.list, .list)
            return (k?.icon ?? "list.bullet", Theme.Kinds.color(item.list))
        case .reminder(let r, _):
            return (r.isAlarm ? "alarm.fill" : "bell.fill", Theme.Kinds.reminders)
        case .entry:
            let k = kinds.kind(draft.kind, .log)
            return (k?.icon ?? "note.text", Theme.Kinds.color(draft.kind))
        }
    }

    /// When it came in and how, only what the row itself carries (rows from before have none).
    private var origin: String? {
        guard !isNew else { return nil }
        let (made, source): (String?, String?)
        switch subject {
        case .item(let item, _, _): (made, source) = (item.createdAt, item.source)
        case .reminder(let r, _): (made, source) = (r.createdAt, r.source)
        case .entry(let e): (made, source) = (nil, e.source)
        }
        var parts: [String] = []
        if let source, Self.sources.contains(source) { parts.append(lang.s("blocks.detail.from." + source)) }
        if let when = NotificationManager.parseISO(made ?? "") {
            let ago = TimeWords.away(when, lang: lang)
                ?? when.formatted(Date.FormatStyle().day().month(.abbreviated).year().locale(AppLocale.current))
            parts.append(String(format: lang.s("blocks.detail.added"), ago))
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// The ways in that mean something to him; "system" (her own jobs) says nothing.
    private static let sources = ["chat", "voice", "robot", "app"]

    /// The list a task belongs to, when it is not the screen it was opened from.
    private var listLine: String? {
        guard case .item(let item, _, _) = subject, !isNew else { return nil }
        // Only a name he can read: a list the kinds table has not named yet says nothing.
        let name = item.list.hasPrefix("project:") ? String(item.list.dropFirst("project:".count))
                 : kinds.kind(item.list, .list)?.label(lang.lang)
        guard let name, name != title else { return nil }
        return String(format: lang.s("blocks.detail.inList"), name)
    }

    // MARK: The card

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            header
            if isEntry && isNew && logKinds.count > 1 { kindChips }
            titleField
            if hasNotes { notesField }
            if isEntry && draft.kind == "expense" { expenseFields }
            if isHabit { habitFields } else { timeSection }
            if !isEntry { toggles }
            if let origin { footnote(origin, symbol: "clock.arrow.circlepath") }
            if let listLine { footnote(listLine, symbol: "list.bullet") }
            if !isNew { talkRow }
            actions
        }
        .onAppear { if isNew { titleFocused = true } }
        // Kept as it is made: a moment after the last change, so typing is not sent letter by letter.
        .task(id: draft) {
            guard !isNew, draft != lastSaved, !draft.trimmed.isEmpty else { return }
            try? await Task.sleep(for: .milliseconds(500))
            guard !Task.isCancelled else { return }
            keep()
        }
        .onDisappear { closed() }
    }

    private var header: some View {
        HStack(spacing: Theme.Spacing.sm) {
            KindIcon(symbol: icon.symbol, color: icon.color, size: 28)
            Text(title)
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    private var titleField: some View {
        TextField(lang.s(isReminder ? "blocks.reminderPlaceholder"
                         : isEntry ? "blocks.entryPlaceholder" : "blocks.itemPlaceholder"),
                  text: $draft.text, axis: .vertical)
            .scaledFont(26, weight: .bold, design: .rounded)
            .foregroundColor(Theme.Colors.primaryText)
            .lineLimit(1...5)
            .focused($titleFocused)
            .submitLabel(.done)
            .accessibilityLabel(lang.s("blocks.detail.titleLabel"))
    }

    private var notesField: some View {
        TextField(lang.s("blocks.notes"), text: $draft.notes, axis: .vertical)
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.secondaryText)
            .lineLimit(1...6)
    }

    private var kindChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(logKinds) { k in
                    chip(k.label(lang.lang), symbol: k.icon, on: draft.kind == k.name) { draft.kind = k.name }
                }
            }
        }
    }

    private var expenseFields: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            TextField(lang.s("blocks.amount"), text: $draft.amount)
                .keyboardType(.decimalPad)
                .scaledFont(22, weight: .semibold, design: .rounded)
                .monospacedDigit()
                .padding(Theme.Spacing.sm)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.Colors.surface))
            CategoryPicker(selection: $draft.category)
        }
    }

    // MARK: Time

    @ViewBuilder
    private var timeSection: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if let time = draft.time {
                Button { withAnimation(Animation.snappy.reduced) { exactTime.toggle() } } label: {
                    HStack(spacing: Theme.Spacing.sm) {
                        Image(systemName: "clock").foregroundColor(Theme.Colors.accent)
                        // Said again every half minute, so «بعد ٢٣ دقيقة» stays true while it is open.
                        TimelineView(.periodic(from: .now, by: 30)) { context in
                            Text(TimeWords.text(time, now: context.date, lang: lang))
                                .font(Theme.Typography.headline)
                                .foregroundColor(Theme.Colors.primaryText)
                                .contentTransition(.numericText())
                                .multilineTextAlignment(.leading)
                        }
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.down")
                            .font(.footnote.weight(.semibold))
                            .foregroundColor(Theme.Colors.tertiaryText)
                            .rotationEffect(.degrees(exactTime ? 180 : 0))
                            .accessibilityHidden(true)
                    }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint(lang.s("blocks.detail.pickTime"))
                if exactTime {
                    DatePicker(lang.s("blocks.when"), selection: Binding(get: { time }, set: { draft.time = $0 }),
                               in: timeRange)
                        .datePickerStyle(.compact)
                        .labelsHidden()
                }
            }
            if !isEntry {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Theme.Spacing.sm) {
                        quick("blocks.quick.15") { Date().addingTimeInterval(15 * 60) }
                        quick("blocks.quick.hour") { Date().addingTimeInterval(3600) }
                        quick("blocks.quick.tonight") { EditTimes.next(hour: 21) }
                        quick("blocks.quick.morning") { EditTimes.tomorrow(hour: 9) }
                        if !isReminder && draft.time != nil {
                            chip(lang.s("blocks.detail.noTime"), symbol: "xmark", on: false) {
                                draft.time = nil
                                draft.repeatRule = ""
                            }
                        }
                    }
                }
            } else if draft.time == nil {
                chip(lang.s("blocks.detail.addTime"), symbol: "clock", on: false) { draft.time = Date() }
            }
            if allowRepeat && draft.time != nil {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Theme.Spacing.sm) {
                        ForEach(repeatChoices, id: \.self) { rule in
                            chip(lang.s(repeatKey(rule)), symbol: rule.isEmpty ? "1.circle" : "repeat",
                                 on: draft.repeatRule == rule) { draft.repeatRule = rule }
                        }
                    }
                }
            }
        }
    }

    private var timeRange: ClosedRange<Date> {
        isEntry ? Date.distantPast...Date() : isReminder ? Date()...Date.distantFuture
                : Date.distantPast...Date.distantFuture
    }

    private func repeatKey(_ rule: String) -> String {
        switch rule {
        case "daily": return "blocks.repeatDaily"
        case "weekly": return "blocks.repeatWeekly"
        case "monthly": return "blocks.repeatMonthly"
        case "yearly": return "blocks.repeatYearly"
        default: return "blocks.repeatNone"
        }
    }

    private func quick(_ key: String, _ when: @escaping () -> Date) -> some View {
        chip(lang.s(key), symbol: nil, on: false) { draft.time = when() }
    }

    // MARK: Habit

    private var habitFields: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(lang.s("blocks.habitDays"))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            WeekdayPicker(days: $draft.days)
            HStack(spacing: Theme.Spacing.sm) {
                chip(lang.s("blocks.remindMe"), symbol: "bell", on: draft.habitTime != nil) {
                    draft.habitTime = draft.habitTime == nil ? EditTimes.next(hour: 20) : nil
                }
                if let at = draft.habitTime {
                    DatePicker(lang.s("blocks.when"), selection: Binding(get: { at }, set: { draft.habitTime = $0 }),
                               displayedComponents: .hourAndMinute)
                        .labelsHidden()
                }
            }
        }
    }

    // MARK: Switches

    @ViewBuilder
    private var toggles: some View {
        HStack(spacing: Theme.Spacing.sm) {
            if case .item = subject {
                chip(lang.s("blocks.important"), symbol: "star", on: draft.important) { draft.important.toggle() }
            }
            if isReminder && allowRepeat {
                chip(lang.s("blocks.alarm"), symbol: "alarm", on: draft.alarm.on) {
                    draft.alarm.on.toggle()
                    if !draft.alarm.on { draft.alarm.breaksFocus = false }
                }
                if draft.alarm.on {
                    chip(lang.s("blocks.alarmFocus"), symbol: "moon", on: draft.alarm.breaksFocus) {
                        draft.alarm.breaksFocus.toggle()
                    }
                }
            }
        }
        if isReminder && allowRepeat && draft.alarm.on {
            footnote(lang.s(draft.alarm.breaksFocus ? "blocks.alarmFocusNote" : "blocks.alarmNote"), symbol: nil)
        }
    }

    private func footnote(_ text: String, symbol: String?) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if let symbol { Image(systemName: symbol).accessibilityHidden(true) }
            Text(text).fixedSize(horizontal: false, vertical: true)
        }
        .font(Theme.Typography.caption)
        .foregroundColor(Theme.Colors.tertiaryText)
    }

    // MARK: Talk, done, delete

    /// Changing it by talk: the chat opens with the row named.
    private var talkRow: some View {
        Button {
            ChatPrefill.shared.open(String(format: lang.s("blocks.detail.talkPrefill"), draft.trimmed))
            dismiss()
        } label: {
            HStack(spacing: Theme.Spacing.sm) {
                SandyAvatar(size: 26, mood: .happy)
                Text(lang.s("blocks.detail.talk"))
                    .font(Theme.Typography.callout)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                Image(systemName: "bubble.left.and.text.bubble.right")
                    .foregroundColor(Theme.Colors.accent)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, Theme.Spacing.md)
            .frame(minHeight: 48)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Theme.Colors.surface))
        }
        .buttonStyle(PressScale())
    }

    private var actions: some View {
        HStack(spacing: Theme.Spacing.sm) {
            if let delete, !isNew {
                Button {
                    deleted = true
                    Haptics.play(.selection)
                    delete()
                    dismiss()
                } label: {
                    Label(lang.s("blocks.delete"), systemImage: "trash")
                        .font(Theme.Typography.callout)
                        .frame(minHeight: 44)
                        .padding(.horizontal, Theme.Spacing.md)
                }
                .buttonStyle(PressScale())
                .foregroundColor(Theme.Colors.danger)
            }
            Spacer(minLength: 0)
            Button {
                if isNew {
                    guard !draft.trimmed.isEmpty else { return }
                    Haptics.play(.success)
                    save(draft)
                    lastSaved = draft
                }
                dismiss()
            } label: {
                Text(lang.s(isNew ? "blocks.detail.add" : "common.done"))
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .padding(.horizontal, Theme.Spacing.xl)
                    .frame(minHeight: 44)
                    .background(Capsule().fill(Theme.Colors.accent))
            }
            .buttonStyle(PressScale())
            .disabled(draft.trimmed.isEmpty)
            .opacity(draft.trimmed.isEmpty ? 0.5 : 1)
        }
        .padding(.top, Theme.Spacing.xs)
    }

    private func chip(_ text: String, symbol: String?, on: Bool, _ tap: @escaping () -> Void) -> some View {
        Button {
            Haptics.play(.selection)
            withAnimation(Animation.snappy(duration: 0.2).reduced) { tap() }
        } label: {
            HStack(spacing: 4) {
                if let symbol { Image(systemName: on && symbol == "star" ? "star.fill" : symbol) }
                Text(text)
            }
            .font(Theme.Typography.caption)
            .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
            .padding(.horizontal, Theme.Spacing.md)
            .frame(minHeight: 36)
            .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface))
            .contentShape(Capsule())
            .padding(.vertical, 4)
        }
        .buttonStyle(PressScale())
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    // MARK: Keeping

    private func keep() {
        guard draft != lastSaved, !draft.trimmed.isEmpty else { return }
        save(draft)
        lastSaved = draft
    }

    /// Closing: what is still unsaved is kept, and one «تراجع» puts back what it was.
    private func closed() {
        guard !isNew, !deleted else { return }
        keep()
        guard lastSaved != original else { return }
        let before = original
        let save = save
        UndoCenter.shared.offer(String(format: lang.s("blocks.detail.changed"), lastSaved.trimmed),
                                icon: "pencil") { save(before) }
    }
}

/// A button that gives under the finger.
struct PressScale: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.96 : 1)
            .animation(Animation.spring(response: 0.2, dampingFraction: 0.7).reduced, value: configuration.isPressed)
    }
}

/// Words for the chat's field, put there by «احكيلها» on a detail card; or a conversation to open,
/// from a result on Today that came from it.
@MainActor
final class ChatPrefill: ObservableObject {
    static let shared = ChatPrefill()
    @Published var text: String?
    @Published var conversation: String?

    func open(_ words: String) {
        text = words
        DeepLinkRouter.shared.ask(.chat)
    }

    func openConversation(_ id: String) {
        conversation = id
        DeepLinkRouter.shared.ask(.chat)
    }
}
