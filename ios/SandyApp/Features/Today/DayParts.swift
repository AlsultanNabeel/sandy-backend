import SwiftUI

/// A part of the day, by the keys the server knows (`screen_layout.SECTIONS["today"]`).
struct DayPart: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let key: String
    @ObservedObject var day: DayStore
    @Binding var opened: OpenedDay?
    /// On Today itself: its top says her line and what is next, and «يومك» holds what has no time.
    var inToday = false
    /// «كله»: the way to the whole day, opened by the page the part is on.
    let showAll: () -> Void

    /// How much of his day shows before «كله».
    private static let glance = 5

    var body: some View {
        switch key {
        case "sandy_line": if !inToday || day.nudge.isVisible { SandyLine(day: day, nudge: day.nudge) }
        case "waiting": if state.showsHub { WaitingSection(store: day.hub) }
        case "up_next": if !inToday { upNext }
        case "rest_of_day": hisDay
        case "anytime": if !inToday { anytime }
        case "habits": HabitsCard(day: day, opened: $opened)
        case "spent": spent
        default: EmptyView()
        }
    }

    @ViewBuilder private var upNext: some View {
        if let next = day.upNext(lang) {
            NextUpCard(next: next, onOpen: { opened = OpenedDay(next.moment.source) },
                       onDone: { day.done(next.moment.source, api: state.api) })
        }
    }

    /// «يومك»: what has a time in its order, then what has none, and all of it one tap away.
    @ViewBuilder private var hisDay: some View {
        if day.isFirstLoad {
            SkeletonList(rows: 3)
        } else if !day.moments.isEmpty || !day.anytime.isEmpty {
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                GroupHead(title: lang.s("today.yours")) {
                    GroupMore(title: lang.s("today.all"), action: showAll)
                }
                OneTimeTip(tip: RowActionsTip())
                SandyCard {
                    ForEach(day.moments.prefix(Self.glance)) {
                        DayRow(source: $0.source, date: $0.date, day: day, opened: $opened)
                    }
                    ForEach(day.anytime.prefix(max(0, Self.glance - day.moments.count))) {
                        DayRow(source: .task($0), day: day, opened: $opened)
                    }
                }
            }
        }
    }

    @ViewBuilder private var anytime: some View {
        if !day.anytime.isEmpty {
            CardGroup(title: lang.s("today.anytime")) {
                ForEach(day.anytime) { DayRow(source: .task($0), day: day, opened: $opened) }
            }
        }
    }

    /// Today's spending, quietly.
    @ViewBuilder private var spent: some View {
        if day.spentToday > 0 {
            SandyCard {
                NavigationLink { LogView(kind: "expense") } label: {
                    SandyRow(icon: "creditcard",
                             title: String(format: lang.s("today.spent"), AppLocale.number(day.spentToday)))
                }
                .buttonStyle(.row)
            }
        }
    }
}

/// His habits, each with its box for today, and how he is keeping them.
struct HabitsCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @Binding var opened: OpenedDay?

    var body: some View {
        let today = day.habits.today
        if !today.isEmpty {
            let kept = AppLocale.number(today.count - day.habitsLeft) + "/" + AppLocale.number(today.count)
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                CardGroup(title: lang.s("today.habits"), value: kept) {
                    ForEach(today) { h in
                        HabitTick(title: h.text, checked: day.habits.checkedToday[h.id] != nil) {
                            day.habits.toggle(api: state.api, h)
                        }
                        .contextMenu {
                            Button { opened = .habit(h) } label: {
                                Label(lang.s("blocks.edit"), systemImage: "pencil")
                            }
                            Button(role: .destructive) { day.habits.delete(api: state.api, h) } label: {
                                Label(lang.s("blocks.delete"), systemImage: "trash")
                            }
                        }
                        .accessibilityAction(named: lang.s("a11y.edit")) { opened = .habit(h) }
                        .accessibilityAction(named: lang.s("a11y.delete")) { day.habits.delete(api: state.api, h) }
                    }
                }
                .animation(Animation.sandy.reduced, value: today.map(\.id))
                HabitProgressLine(habits: day.habits)
            }
        }
    }
}

/// «كل اليوم»: everything he has today, what has a time, what has none, and his habits. A row
/// swiped to one side is done, to the other deleted.
struct WholeDayPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @State private var opened: OpenedDay?

    var body: some View {
        SandyList {
            if day.moments.isEmpty && day.anytime.isEmpty && day.habits.today.isEmpty {
                EmptyStage(line: lang.s("today.rest"), mood: "happy")
            }
            if !day.moments.isEmpty {
                SandySection(lang.s("today.timed")) {
                    CardRows(day.moments) { row($0.source, $0.date) }
                }
            }
            if !day.anytime.isEmpty {
                SandySection(lang.s("today.anytime")) {
                    CardRows(day.anytime) { row(.task($0), nil) }
                }
            }
            HabitsCard(day: day, opened: $opened).padding(.top, Theme.Spacing.lg)
        }
        .navigationTitle(lang.s("today.whole"))
        .animation(Animation.sandy.reduced, value: day.moments.map(\.id) + day.anytime.map(\.id))
        .pullToRefresh { await day.reload(state) }
        .dayCard($opened, day, api: state.api, lang: lang)
    }

    private func row(_ source: DayMoment.Source, _ date: Date?) -> some View {
        DayRow(source: source, date: date, day: day, opened: $opened)
            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                Button(role: .destructive) { day.delete(source, api: state.api) } label: {
                    Label(lang.s("blocks.delete"), systemImage: "trash")
                }
                .tint(Theme.Colors.deep)
            }
            .swipeActions(edge: .leading, allowsFullSwipe: true) {
                if source.canFinish {
                    Button { day.done(source, api: state.api) } label: {
                        Label(lang.s("blocks.markDone"), systemImage: "checkmark")
                    }
                    .tint(Theme.Colors.body)
                }
            }
    }
}

/// One line from Sandy; a question of hers gets its answer right here.
private struct SandyLine: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @ObservedObject var nudge: DailyNudgeStore

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(alignment: .top, spacing: Theme.Spacing.gap) {
                SandyAvatar(size: 40)
                Text(verbatim: day.line(lang))
                    .font(nudge.asks ? Theme.Typography.strong : Theme.Typography.body)
                    .foregroundColor(Theme.Colors.eye)
                    .fixedSize(horizontal: false, vertical: true)
                    .contentTransition(.opacity)
                    .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
            if nudge.asks { NudgeAnswerField(store: nudge) }
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
        .animation(Animation.sandy.reduced, value: nudge.isVisible)
    }
}
