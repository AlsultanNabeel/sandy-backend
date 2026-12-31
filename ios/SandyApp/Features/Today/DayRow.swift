import SwiftUI

/// One moment of the day: a timed task or a reminder.
struct DayMoment: Identifiable {
    enum Source {
        case task(ListItem), reminder(ScheduleItem)

        var id: String {
            switch self {
            case .task(let item): return "t" + item.id
            case .reminder(let r): return "r" + r.id
            }
        }

        var text: String {
            switch self {
            case .task(let item): return item.text
            case .reminder(let r): return r.text
            }
        }

        /// A repeating reminder has no "done": it comes back on its own.
        var canFinish: Bool {
            if case .reminder(let r) = self { return (r.recurrence ?? "").isEmpty }
            return true
        }

        var isImportant: Bool {
            if case .task(let item) = self { return item.priority == "high" }
            return false
        }
    }

    let date: Date
    let source: Source

    var id: String { source.id }
    var text: String { source.text }
    var canFinish: Bool { source.canFinish }
}

/// One thing of his day, with its time or without: the box that ticks it first, what it is, and
/// its time at the end, in amber once it has passed. A tap opens its card; the rest of what can be
/// done with it is behind a long press.
struct DayRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let source: DayMoment.Source
    var date: Date?
    @ObservedObject var day: DayStore
    @Binding var opened: OpenedDay?
    @State private var ticking = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            row(late: date.map { $0 < context.date } ?? false)
        }
        // A repeating task keeps its id and moves to its next day.
        .onChange(of: date) { ticking = false }
    }

    private func row(late: Bool) -> some View {
        TickRow(text: source.text, icon: source.canFinish ? nil : "repeat", ticking: $ticking,
                tick: { day.done(source, api: state.api) }, open: open, end: {
            RowMarks(time: date.map(Self.time), late: late, important: source.isImportant)
        })
        .contextMenu { menu }
        .rowAccessibility(label: label(late: late), value: source.canFinish ? lang.s("a11y.notDone") : "",
                          hint: lang.s("a11y.rowHint"), open: open, actions: actions)
    }

    static func time(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
    }

    private func open() {
        RowActionsTip().invalidate(reason: .actionPerformed)
        opened = OpenedDay(source)
    }

    private func label(late: Bool) -> String {
        var parts = [date.map(Self.time), source.text].compactMap { $0 }
        if late { parts.append(lang.s("a11y.late")) }
        if source.isImportant { parts.append(lang.s("a11y.important")) }
        return parts.joined(separator: lang.s("common.listSeparator"))
    }

    /// The long-press menu, for the screen reader.
    private var actions: [(name: String, run: () -> Void)] {
        var out: [(name: String, run: () -> Void)] = []
        if case .reminder(let r) = source {
            out.append((lang.s("a11y.snooze15"), { day.snooze(r, minutes: 15, api: state.api) }))
            out.append((lang.s("a11y.snoozeHour"), { day.snooze(r, minutes: 60, api: state.api) }))
        }
        if source.canFinish { out.append((lang.s("a11y.markDone"), { day.done(source, api: state.api) })) }
        out.append((lang.s("a11y.delete"), { day.delete(source, api: state.api) }))
        return out
    }

    @ViewBuilder private var menu: some View {
        if case .reminder(let r) = source {
            Button { day.snooze(r, minutes: 15, api: state.api) } label: {
                Label(lang.s("blocks.quick.15"), systemImage: "clock.arrow.circlepath")
            }
            Button { day.snooze(r, minutes: 60, api: state.api) } label: {
                Label(lang.s("blocks.quick.hour"), systemImage: "clock.arrow.circlepath")
            }
        }
        if source.canFinish {
            Button { day.done(source, api: state.api) } label: {
                Label(lang.s("blocks.markDone"), systemImage: "checkmark")
            }
        }
        Button(action: open) { Label(lang.s("blocks.edit"), systemImage: "pencil") }
        Button(role: .destructive) { day.delete(source, api: state.api) } label: {
            Label(lang.s("blocks.delete"), systemImage: "trash")
        }
    }
}

/// A habit and its box for today.
struct HabitTick: View {
    let title: String
    let checked: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: Theme.Spacing.xs) {
                TickMark(on: checked)
                Text(verbatim: title)
                    .font(Theme.Typography.body)
                    .foregroundColor(checked ? Theme.Colors.quiet : Theme.Colors.text)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .frame(minHeight: 56)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .padding(.leading, -Theme.Spacing.sm)
        .animation(Animation.sandy.reduced, value: checked)
        .sensoryFeedback(.success, trigger: checked) { _, now in now }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityValue(LanguageManager.shared.s(checked ? "a11y.keptToday" : "a11y.notKeptToday"))
        .accessibilityHint(LanguageManager.shared.s("a11y.habitHint"))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction(.default, action)
    }
}
