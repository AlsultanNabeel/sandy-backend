import SwiftUI

/// One moment of the day: a timed task or a reminder.
struct DayMoment: Identifiable {
    enum Source { case task(ListItem), reminder(ScheduleItem) }
    let id: String
    let date: Date
    let text: String
    let source: Source

    /// A repeating reminder has no "done": it comes back on its own.
    var canFinish: Bool {
        if case .reminder(let r) = source { return (r.recurrence ?? "").isEmpty }
        return true
    }

    var isImportant: Bool {
        if case .task(let item) = source { return item.priority == "high" }
        return false
    }
}

/// The rest of today by its times: what is late first, its time in amber, then what comes.
struct DayTimes: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dynamicTypeSize) private var typeSize
    let moments: [DayMoment]
    /// Ticked: a task is done, a one-off reminder is closed.
    let onDone: (DayMoment.Source) -> Void
    /// Tapped: opens its card.
    let onOpen: (DayMoment.Source) -> Void
    let onSnooze: (ScheduleItem, Int) -> Void
    let onDelete: (DayMoment.Source) -> Void

    /// The time column grows with the text, so «١٠:٣٠ م» never wraps.
    private var timeWidth: CGFloat {
        typeSize.isAccessibilitySize ? 128 : typeSize >= .xLarge ? 96 : 80
    }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            VStack(alignment: .leading, spacing: 0) {
                ForEach(moments) { row($0, late: $0.date < context.date) }
            }
        }
    }

    private func time(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
    }

    private func row(_ m: DayMoment, late: Bool) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Text(time(m.date))
                .font(Theme.Typography.strong)
                .foregroundColor(late ? Theme.Colors.warning : Theme.Colors.ice)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(width: timeWidth, alignment: .leading)
            Text(verbatim: m.text)
                .foregroundColor(Theme.Colors.text)
                .lineLimit(2)
            Spacer(minLength: 0)
            if m.isImportant { mark("flag") }
            if m.canFinish {
                Button { onDone(m.source) } label: { TickMark(on: false) }.buttonStyle(PressScale())
            } else {
                mark("repeat").frame(width: 44)
            }
        }
        .frame(minHeight: 52)
        .contentShape(Rectangle())
        .onTapGesture { onOpen(m.source) }
        .contextMenu { menu(m) }
        .rowAccessibility(label: label(m, late: late), hint: lang.s("a11y.rowHint"),
                          open: { onOpen(m.source) }, actions: actions(m))
    }

    private func mark(_ name: String) -> some View {
        Image(systemName: name).symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.ice)
    }

    private func label(_ m: DayMoment, late: Bool) -> String {
        var parts = [time(m.date), m.text]
        if late { parts.append(lang.s("a11y.late")) }
        if m.isImportant { parts.append(lang.s("a11y.important")) }
        return parts.joined(separator: lang.s("common.listSeparator"))
    }

    /// The long-press menu, for the screen reader.
    private func actions(_ m: DayMoment) -> [(name: String, run: () -> Void)] {
        var out: [(name: String, run: () -> Void)] = []
        if case .reminder(let r) = m.source {
            out.append((lang.s("a11y.snooze15"), { onSnooze(r, 15) }))
            out.append((lang.s("a11y.snoozeHour"), { onSnooze(r, 60) }))
        }
        if m.canFinish { out.append((lang.s("a11y.markDone"), { onDone(m.source) })) }
        out.append((lang.s("a11y.delete"), { onDelete(m.source) }))
        return out
    }

    @ViewBuilder
    private func menu(_ m: DayMoment) -> some View {
        if case .reminder(let r) = m.source {
            Button { onSnooze(r, 15) } label: {
                Label(lang.s("blocks.quick.15"), systemImage: "clock.arrow.circlepath")
            }
            Button { onSnooze(r, 60) } label: {
                Label(lang.s("blocks.quick.hour"), systemImage: "clock.arrow.circlepath")
            }
        }
        if m.canFinish {
            Button { onDone(m.source) } label: { Label(lang.s("blocks.markDone"), systemImage: "checkmark") }
        }
        Button { onOpen(m.source) } label: { Label(lang.s("blocks.edit"), systemImage: "pencil") }
        Button(role: .destructive) { onDelete(m.source) } label: {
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
            HStack(spacing: 0) {
                TickMark(on: checked)
                Text(verbatim: title)
                    .font(Theme.Typography.body)
                    .foregroundColor(checked ? Theme.Colors.quiet : Theme.Colors.text)
                    .lineLimit(1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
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
