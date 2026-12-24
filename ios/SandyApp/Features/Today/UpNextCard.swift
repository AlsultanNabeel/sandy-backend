import SwiftUI

/// «الجاي», big: the next timed thing, its time large and how far it is in words, kept true
/// as the minutes pass. With nothing left today it is tomorrow's first thing, said so.
/// A tap opens its card; the circle ticks it (a repeating reminder has none, it comes back).
struct UpNextCard: View {
    @EnvironmentObject var lang: LanguageManager
    let moment: RibbonMoment
    /// Not today: the first thing of a coming day.
    let tomorrow: Bool
    let onOpen: () -> Void
    let onDone: () -> Void
    @State private var ticked = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { context in
            HStack(alignment: .center, spacing: Theme.Spacing.md) {
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(lang.s(tomorrow && Calendar.current.isDateInTomorrow(moment.date)
                                ? "today.nextTomorrow" : "today.next"))
                        .scaledFont(13, weight: .semibold, design: .rounded)
                        .foregroundColor(Theme.Colors.tertiaryText)
                    HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                        Text(clock)
                            .scaledFont(38, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                            .foregroundColor(Theme.Colors.primaryText)
                            .contentTransition(.numericText())
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                        if let away = away(context.date) {
                            Text(away)
                                .font(Theme.Typography.subheadline)
                                .foregroundColor(Theme.Colors.secondaryText)
                                .contentTransition(.numericText())
                                .lineLimit(1)
                                .minimumScaleFactor(0.8)
                        }
                    }
                    HStack(spacing: Theme.Spacing.sm) {
                        Image(systemName: icon)
                            .foregroundColor(color)
                            .accessibilityHidden(true)
                        Text(verbatim: moment.text)
                            .scaledFont(18, weight: .semibold, relativeTo: .title3)
                            .foregroundColor(ticked ? Theme.Colors.tertiaryText : Theme.Colors.primaryText)
                            .strikethrough(ticked, color: Theme.Colors.tertiaryText)
                            .lineLimit(2)
                    }
                }
                Spacer(minLength: 0)
                if canTick {
                    Button(action: tick) {
                        Image(systemName: ticked ? "checkmark.circle.fill" : "circle")
                            .scaledFont(28, weight: .regular)
                            .foregroundColor(ticked ? Theme.Colors.success : color)
                            .contentTransition(.symbolEffect(.replace))
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(PressScale())
                    .accessibilityLabel(lang.s("a11y.markDone"))
                }
            }
            .padding(Theme.Spacing.lg)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
            .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
            .onTapGesture(perform: onOpen)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { onOpen() }
        }
        // A repeating task keeps its id and moves to its next day.
        .onChange(of: "\(moment.id)|\(moment.date)") { ticked = false }
    }

    private var clock: String {
        let time = moment.date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
        guard tomorrow else { return time }
        if Calendar.current.isDateInTomorrow(moment.date) { return time }
        // Further off than tomorrow: the day goes with it.
        return moment.date.formatted(Date.FormatStyle().weekday(.abbreviated).locale(AppLocale.current)) + " " + time
    }

    /// How far, in words; not for tomorrow's first thing, whose label already says when.
    private func away(_ now: Date) -> String? {
        if tomorrow && Calendar.current.isDateInTomorrow(moment.date) { return nil }
        return TimeWords.away(moment.date, now: now, lang: lang)
    }

    private var icon: String {
        if case .reminder = moment.source { return "bell.fill" }
        return "checklist"
    }

    private var color: Color {
        if case .reminder = moment.source { return Theme.Kinds.reminders }
        return Theme.Kinds.doing
    }

    /// A repeating reminder has no "done".
    private var canTick: Bool {
        if case .reminder(let r) = moment.source { return (r.recurrence ?? "").isEmpty }
        return true
    }

    /// The tick shows and strikes first, then the row goes and the next one comes up.
    private func tick() {
        guard !ticked else { return }
        withAnimation(Animation.spring(response: 0.3, dampingFraction: 0.7).reduced) { ticked = true }
        Task { @MainActor in
            if !UIAccessibility.isReduceMotionEnabled { try? await Task.sleep(for: .milliseconds(450)) }
            withAnimation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced) { onDone() }
            // Still here a while later: the tick did not go through and it was put back.
            try? await Task.sleep(for: .seconds(3))
            ticked = false
        }
    }
}
