import SwiftUI

/// The way to the rest of the day from outside it: a link to what waits, the quick-add shortcut
/// and widget.
@MainActor
final class RestOfDay: ObservableObject {
    static let shared = RestOfDay()
    @Published var isOpen = false
    /// The ask bar takes the keyboard as soon as it is there.
    @Published var writes = false

    func open(writing: Bool = false) {
        isOpen = true
        writes = writing
    }
}

/// «باقي اليوم»: his built-in page `today` in his order and sizes (`PageCanvas`), and the ask bar by
/// the thumb.
struct RestOfDayPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @ObservedObject private var page = LayoutStore.shared.model("today")
    @StateObject private var editor = PageEditor(pageID: "today")
    @State private var opened: OpenedDay?

    var body: some View {
        DevicePage(devices: day.devices) { open, edit in
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                    if day.offline { OfflineBanner() }
                    // This page's own parts, and any feature, device, part of another page or page
                    // of his he put here. The next thing has its own view, so here it shows only to
                    // be arranged.
                    PageCanvas(model: page, editor: editor, devices: day.devices, family: "today",
                               part: { key in
                                   if key != "up_next" || editor.isEditing {
                                       DayPart(key: key, day: day, opened: $opened)
                                   }
                               },
                               openDevice: open, editDevice: edit)
                }
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.bottom, Theme.Spacing.xl)
            }
        }
        // The ask bar by the thumb: over the tabs, under everything it changes.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !editor.isEditing {
                AskBar { await day.reload(state) }
                    .padding(.horizontal, Theme.Spacing.lg)
                    .padding(.vertical, Theme.Spacing.sm)
                    .background(Theme.Colors.home.ignoresSafeArea(edges: [.horizontal, .bottom]))
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .background(SandyBackground())
        .navigationTitle(lang.s("today.restOfDay"))
        .followsDay(day, state)
        .pullToRefresh { await day.reload(state) }
        .dayCard($opened, day, api: state.api, lang: lang)
    }
}

/// A part of the day, by the keys the server knows (`screen_layout.SECTIONS["today"]`).
struct DayPart: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let key: String
    @ObservedObject var day: DayStore
    @Binding var opened: OpenedDay?

    var body: some View {
        switch key {
        case "sandy_line": SandyLine(day: day, nudge: day.nudge)
        case "waiting": if state.showsHub { WaitingSection(store: day.hub) }
        case "up_next": upNext
        case "rest_of_day": restOfDay
        case "anytime": anytime
        case "habits": habits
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

    @ViewBuilder private var restOfDay: some View {
        if day.isFirstLoad {
            SkeletonList(rows: 3)
        } else if !day.moments.isEmpty || !day.anytime.isEmpty {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                OneTimeTip(tip: RowActionsTip())
                if !day.restOfDay.isEmpty { times }
            }
        }
    }

    private var times: some View {
        DayTimes(moments: day.restOfDay,
                 onDone: { day.done($0, api: state.api) },
                 onOpen: {
                     RowActionsTip().invalidate(reason: .actionPerformed)
                     opened = OpenedDay($0)
                 },
                 onSnooze: { r, minutes in
                     withAnimation { day.reminders.snooze(api: state.api, r, minutes: minutes) }
                 },
                 onDelete: { day.delete($0, api: state.api) })
    }

    @ViewBuilder private var anytime: some View {
        if !day.anytime.isEmpty {
            SandyGroup(title: lang.s("today.anytime")) {
                VStack(spacing: 0) { ForEach(day.anytime) { anytimeRow($0) } }
            }
        }
    }

    private func anytimeRow(_ item: ListItem) -> some View {
        SandyRow(title: item.text) {
            if item.priority == "high" {
                Image(systemName: "flag").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.ice)
            }
            Button { day.done(.task(item), api: state.api) } label: { TickMark(on: false) }
                .buttonStyle(PressScale())
        }
        .onTapGesture { opened = .task(item) }
        .contextMenu { menu(edit: .task(item)) { day.tasks.delete(api: state.api, item) } }
        .rowAccessibility(label: A11yText.item(item),
                          value: lang.s("a11y.notDone"), hint: lang.s("a11y.rowHint"),
                          open: { opened = .task(item) },
                          actions: [(lang.s("a11y.markDone"), { day.done(.task(item), api: state.api) }),
                                    (lang.s("a11y.delete"), { day.tasks.delete(api: state.api, item) })])
    }

    @ViewBuilder private var habits: some View {
        let today = day.habits.today
        if !today.isEmpty {
            let kept = AppLocale.number(today.count - day.habitsLeft) + "/" + AppLocale.number(today.count)
            SandyGroup(title: lang.s("today.habits"), value: kept) {
                ForEach(today) { h in
                    HabitTick(title: h.text, checked: day.habits.checkedToday[h.id] != nil) {
                        day.habits.toggle(api: state.api, h)
                    }
                    .contextMenu { menu(edit: .habit(h)) { day.habits.delete(api: state.api, h) } }
                    .accessibilityAction(named: lang.s("a11y.edit")) { opened = .habit(h) }
                    .accessibilityAction(named: lang.s("a11y.delete")) { day.habits.delete(api: state.api, h) }
                }
                .animation(Animation.sandy.reduced, value: today.map(\.id))
                HabitProgressLine(habits: day.habits)
            }
        }
    }

    @ViewBuilder
    private func menu(edit: OpenedDay, delete: @escaping () -> Void) -> some View {
        Button { opened = edit } label: { Label(lang.s("blocks.edit"), systemImage: "pencil") }
        Button(role: .destructive, action: delete) { Label(lang.s("blocks.delete"), systemImage: "trash") }
    }

    /// Today's spending, quietly.
    @ViewBuilder private var spent: some View {
        if day.spentToday > 0 {
            NavigationLink { LogView(kind: "expense") } label: {
                SandyRow(icon: "creditcard",
                         title: String(format: lang.s("today.spent"), AppLocale.number(day.spentToday))) {
                    Image(systemName: "chevron.forward").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.quiet)
                }
            }
            .buttonStyle(.plain)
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
            HStack(alignment: .top, spacing: Theme.Spacing.md) {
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
