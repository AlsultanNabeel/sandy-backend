import SwiftUI

/// A row opened to read and change, or a new one: its words, its time, its switches, and its one button.
struct BlockDetailCard: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    @ObservedObject private var life = LifeStatsStore.shared
    let subject: BlockSubject
    /// The list or screen it belongs to, said at the top.
    let title: String
    /// A new row (the add sheet): kept only on «ضيف».
    let isNew: Bool
    /// Log kinds he may pick for a new log row.
    var logKinds: [BlockKind] = []
    let save: (BlockDraft) -> Void
    var delete: (() -> Void)?
    /// It can be done: the card's main button, in place of the one that only closes it.
    var finish: (() -> Void)?
    let dismiss: () -> Void

    @State private var draft: BlockDraft
    /// What was there when the card opened, for the one «تراجع» when it closes.
    private let original: BlockDraft
    @State private var lastSaved: BlockDraft
    /// Deleted or done from here: closing has nothing to put back.
    @State private var deleted = false
    @State private var exactTime = false
    @FocusState private var titleFocused: Bool

    init(subject: BlockSubject, title: String, isNew: Bool = false, draft: BlockDraft? = nil,
         logKinds: [BlockKind] = [], save: @escaping (BlockDraft) -> Void,
         delete: (() -> Void)? = nil, finish: (() -> Void)? = nil, dismiss: @escaping () -> Void) {
        self.subject = subject
        self.title = title
        self.isNew = isNew
        self.logKinds = logKinds
        self.save = save
        self.delete = delete
        self.finish = finish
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

    private var icon: String {
        switch subject {
        case .item(let item, _, _): return kinds.kind(item.list, .list)?.icon ?? "list.bullet"
        case .reminder(let r, _): return r.isAlarm ? "alarm" : "bell"
        case .entry: return kinds.kind(draft.kind, .log)?.icon ?? "note.text"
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
            if case .entry(let entry) = subject, let receipt = ReceiptDetails(entry) {
                ReceiptLines(receipt: receipt)
            }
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
        Label(title, systemImage: icon)
            .font(Theme.Typography.quiet)
            .foregroundColor(Theme.Colors.quiet)
            .lineLimit(1)
    }

    private var titleField: some View {
        TextField(lang.s(isReminder ? "blocks.reminderPlaceholder"
                         : isEntry ? "blocks.entryPlaceholder" : "blocks.itemPlaceholder"),
                  text: $draft.text, axis: .vertical)
            .font(Theme.Typography.heading)
            .foregroundColor(Theme.Colors.eye)
            .lineLimit(1...5)
            .focused($titleFocused)
            .submitLabel(.done)
            .accessibilityLabel(lang.s("blocks.detail.titleLabel"))
    }

    private var notesField: some View {
        TextField(lang.s("blocks.notes"), text: $draft.notes, axis: .vertical)
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.quiet)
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
            HStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("blocks.amount"), text: $draft.amount)
                    .keyboardType(.decimalPad)
                    .font(Theme.Typography.heading)
                    .foregroundColor(Theme.Colors.eye)
                    .frame(minHeight: 44)
                if isNew { CurrencyMenu(picked: $draft.currency) }
            }
            .writingField(false)
            if let line = currencyLine { footnote(line, symbol: "banknote") }
            CategoryPicker(selection: $draft.category)
        }
    }

    /// Under the amount: what he paid in another currency, or what the one he picks will do.
    private var currencyLine: String? {
        if case .entry(let entry) = subject, !isNew {
            guard let paid = entry.paid else { return nil }
            return String(format: lang.s(entry.amount == nil ? "blocks.paidWaits" : "blocks.paid"),
                          CurrencyRow.said(paid.amount, paid.currency))
        }
        guard let mine = life.stats.currency else { return nil }
        if mine.isEmpty { return lang.s("blocks.currencyFirst") }
        guard let other = draft.currency, other != mine else { return nil }
        return String(format: lang.s("blocks.currencyOther"), CurrencyRow.name(mine))
    }

    // MARK: Time

    @ViewBuilder
    private var timeSection: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if let time = draft.time {
                Button { withAnimation(Animation.snappy.reduced) { exactTime.toggle() } } label: {
                    // Said again every half minute, so «بعد ٢٣ دقيقة» stays true while it is open.
                    TimelineView(.periodic(from: .now, by: 30)) { context in
                        // Weekly on chosen days, the day said is the one it rings on.
                        SandyRow(icon: "clock", title: TimeWords.text((isReminder ? draft.firstRing : nil) ?? time,
                                                                      now: context.date, lang: lang)) {
                            Image(systemName: "chevron.down")
                                .symbol(Theme.Icon.sm)
                                .foregroundColor(Theme.Colors.quiet)
                                .rotationEffect(.degrees(exactTime ? 180 : 0))
                                .accessibilityHidden(true)
                        }
                    }
                }
                .buttonStyle(.rowAction)
                .padding(.horizontal, Theme.Spacing.md)
                .cardSurface()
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
                // None picked is the day of its time.
                if isReminder && draft.repeatRule == "weekly" { WeekdayPicker(days: $draft.days) }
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
            GroupLabel(title: lang.s("blocks.habitDays"))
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
        .font(Theme.Typography.quiet)
        .foregroundColor(Theme.Colors.quiet)
    }

    // MARK: Talk, done, delete

    /// Changing it by talk: the chat opens with the row named.
    private var talkRow: some View {
        Button {
            ChatPrefill.shared.open(String(format: lang.s("blocks.detail.talkPrefill"), draft.trimmed))
            dismiss()
        } label: {
            SandyRow(icon: "bubble", title: lang.s("blocks.detail.talk"))
        }
        .buttonStyle(.row)
        .padding(.horizontal, Theme.Spacing.md)
        .cardSurface()
    }

    private var actions: some View {
        VStack(spacing: Theme.Spacing.xs) {
            SandyButton(title: lang.s(isNew ? "blocks.detail.add" : finish == nil ? "common.done" : "today.finish")) {
                if isNew {
                    guard canAdd else { return }
                    Haptics.play(.success)
                    save(draft)
                    lastSaved = draft
                } else if let finish {
                    keep()
                    deleted = true
                    finish()
                }
                dismiss()
            }
            .disabled(!canAdd)
            .accessibilityIdentifier("cardMain")
            if let delete, !isNew {
                Button(lang.s("blocks.delete")) {
                    deleted = true
                    Haptics.play(.selection)
                    delete()
                    dismiss()
                }
                .buttonStyle(.sandyLink)
            }
        }
        .padding(.top, Theme.Spacing.sm)
    }

    private var canAdd: Bool { !draft.trimmed.isEmpty && !(isNew && draft.needsCurrency) }

    private func chip(_ text: String, symbol: String?, on: Bool, _ tap: @escaping () -> Void) -> some View {
        Button {
            Haptics.play(.selection)
            withAnimation(Animation.snappy(duration: 0.2).reduced) { tap() }
        } label: {
            HStack(spacing: Theme.Spacing.xs) {
                if let symbol { Image(systemName: symbol) }
                Text(text)
            }
            .chip(on)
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
