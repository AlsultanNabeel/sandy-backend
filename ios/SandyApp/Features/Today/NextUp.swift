import SwiftUI

/// The next timed thing in words: how it is called, when, and how far off it is, kept true as the
/// minutes pass. With nothing left today it is tomorrow's first thing, said so.
@MainActor
struct NextUp {
    let moment: DayMoment
    /// Not today: the first thing of a coming day.
    let later: Bool
    let lang: LanguageManager

    private var isTomorrow: Bool { later && Calendar.current.isDateInTomorrow(moment.date) }

    /// «الجاي · بعد ساعتين»; «أول إشي بكرا» says when by itself.
    func caption(_ now: Date) -> String {
        if isTomorrow { return lang.s("today.nextTomorrow") }
        return [lang.s("today.next"), TimeWords.away(moment.date, now: now, lang: lang)]
            .compactMap { $0 }.joined(separator: " · ")
    }

    /// «الساعة 4:15», with the day when it is further off than tomorrow.
    var clock: String {
        let time = moment.date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(AppLocale.current))
        let at = String(format: lang.s("today.at"), time)
        guard later, !isTomorrow else { return at }
        return moment.date.formatted(Date.FormatStyle().weekday(.wide).locale(AppLocale.current)) + " · " + at
    }

    /// A repeating reminder has no "done": it comes back on its own.
    var canFinish: Bool { moment.canFinish }
}

/// «الجاي» as a part on another of his pages: the next thing in a card, its box to tick.
struct NextUpCard: View {
    @EnvironmentObject var lang: LanguageManager
    let next: NextUp
    let onOpen: () -> Void
    let onDone: () -> Void
    @State private var ticking = false

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                TimelineView(.periodic(from: .now, by: 30)) { context in
                    Text(verbatim: next.caption(context.date))
                        .font(Theme.Typography.quiet)
                        .foregroundColor(Theme.Colors.quiet)
                }
                Text(verbatim: next.moment.text)
                    .font(Theme.Typography.heading)
                    .foregroundColor(ticking ? Theme.Colors.quiet : Theme.Colors.eye)
                    .strikethrough(ticking, color: Theme.Colors.quiet)
                    .lineLimit(2)
                Text(verbatim: next.clock).foregroundColor(Theme.Colors.text)
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { onOpen() }
            Spacer(minLength: 0)
            if next.canFinish { TickBox(checked: false, ticking: $ticking, action: onDone) }
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
        // A repeating task keeps its id and moves to its next day.
        .onChange(of: "\(next.moment.id)|\(next.moment.date)") { ticking = false }
    }
}
