import SwiftUI

/// His past focus sessions on a page of their own, opened from the Focus page (owner, 16 Dec:
/// «بصفحة داخل صفحة التركيز… يكون في بحث او تقسيم مرتب»). Grouped by day, week or month, each
/// group with its total and folded except the newest; a search over what the sessions were on,
/// asked of the server so old sessions are found too; and older sessions a page at a time on a
/// button, never an endless scroll.
struct FocusHistoryView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    static let pageSize = 100

    @State private var sessions: [FocusSession] = []
    @State private var grouping: FocusLog.Grouping = .week
    @State private var search = ""
    @State private var loading = false
    @State private var reachedEnd = false
    @State private var failed = false
    /// The last read asked for: one from before a new search is not shown.
    @State private var turn = 0
    /// Groups whose open or folded state he flipped (the newest starts open, the rest folded).
    @State private var flipped: Set<Date> = []

    private var groups: [FocusLog.Group] { FocusLog.groups(sessions, by: grouping) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                SandySegments(options: FocusLog.Grouping.allCases
                                .map { ($0, FocusHistoryText.grouping($0, lang: lang)) },
                              picked: $grouping)
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(lang.s("focus.history.groupBy"))
                    .onChange(of: grouping) { _, _ in flipped = [] }

                if failed { SandyNotice(lang.s("focus.history.loadFailed"), kind: .gentleWarning) }

                if groups.isEmpty && !loading {
                    EmptyStage(line: lang.s(search.isEmpty ? "focus.history.empty" : "focus.history.noMatch"))
                }

                // The best stretch, for the lines of the others to be measured by.
                let best = groups.map(\.minutes).max() ?? 0
                ForEach(Array(groups.enumerated()), id: \.element.id) { index, group in
                    FocusGroupRows(group: group, grouping: grouping, best: best,
                                   open: (index == 0) != flipped.contains(group.id)) {
                        if flipped.contains(group.id) { flipped.remove(group.id) } else { flipped.insert(group.id) }
                    }
                }

                if !reachedEnd && !sessions.isEmpty {
                    SandyButton(title: lang.s("focus.history.older"), weight: .second, isLoading: loading) {
                        Task { await load(reset: false) }
                    }
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .overlay { if loading && sessions.isEmpty { LoadingDots() } }
        .searchable(text: $search, prompt: lang.s("focus.history.search"))
        .navigationTitle(lang.s("focus.history.title"))
        .pullToRefresh { await load(reset: true) }
        // A new search reads from the newest again, a moment after he stops typing.
        .task(id: search) {
            if !search.isEmpty { try? await Task.sleep(nanoseconds: 350_000_000) }
            if Task.isCancelled { return }
            await load(reset: true)
        }
    }

    private func load(reset: Bool) async {
        turn += 1
        let mine = turn
        loading = true
        defer { if mine == turn { loading = false } }
        let before = reset ? nil : sessions.last?.startedAt
        do {
            let page = try await state.api.getFocusHistory(limit: Self.pageSize, before: before, search: search)
            guard !Task.isCancelled, mine == turn else { return }
            failed = false
            sessions = reset ? page : sessions + page
            reachedEnd = page.count < Self.pageSize
            if reset { flipped = [] }
        } catch {
            if !Task.isCancelled, mine == turn { failed = true }
        }
    }
}

/// One day, week or month: its name and total on a line he taps to open or fold it, then each
/// session with when it began, what it was on and its minutes; one he stopped early says so.
private struct FocusGroupRows: View {
    @EnvironmentObject var lang: LanguageManager
    let group: FocusLog.Group
    let grouping: FocusLog.Grouping
    /// The longest of the groups shown, in minutes.
    let best: Int
    let open: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                Haptics.play(.selection)
                withAnimation(Animation.easeInOut(duration: 0.2).reduced) { toggle() }
            } label: {
                VStack(alignment: .leading, spacing: 0) {
                    SandyRow(title: FocusHistoryText.name(group.start, grouping, lang: lang),
                             detail: lang.n("focus.history.count", group.entries.count),
                             value: AppLocale.minutes(group.minutes, short: true))
                    FillLine(share: best > 0 ? Double(group.minutes) / Double(best) : 0).accessibilityHidden(true)
                        .padding(.bottom, Theme.Spacing.md)
                }
            }
            .buttonStyle(.rowAction)
            .accessibilityAddTraits(.isHeader)
            .accessibilityHint(lang.s(open ? "focus.history.fold" : "focus.history.open"))

            if open {
                ForEach(group.entries) { entry in row(entry) }
            }
        }
        .padding(.horizontal, Theme.Spacing.md)
        .cardSurface()
    }

    private func row(_ entry: FocusLog.Entry) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
            Text(FocusHistoryText.when(entry.at, grouping))
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.quiet)
                .monospacedDigit()
            Text(entry.label.isEmpty ? lang.s("focus.history.noLabel") : entry.label)
                .foregroundColor(Theme.Colors.text)
                .lineLimit(1)
            Spacer(minLength: Theme.Spacing.sm)
            if !entry.completed {
                Text(lang.s("focus.history.stopped"))
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.quiet)
            }
            Text(AppLocale.minutes(entry.minutes, short: true))
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.quiet)
                .monospacedDigit()
        }
        .frame(minHeight: 40)
        .accessibilityElement(children: .combine)
    }
}

/// The page's words for a group and a session's time.
@MainActor
enum FocusHistoryText {
    static func grouping(_ g: FocusLog.Grouping, lang: LanguageManager) -> String {
        switch g {
        case .day: return lang.s("focus.history.byDay")
        case .week: return lang.s("focus.history.byWeek")
        case .month: return lang.s("focus.history.byMonth")
        }
    }

    static func name(_ start: Date, _ grouping: FocusLog.Grouping, lang: LanguageManager,
                     calendar: Calendar = .current, now: Date = Date()) -> String {
        switch grouping {
        case .day:
            if calendar.isDateInToday(start) { return lang.s("focus.history.today") }
            if calendar.isDateInYesterday(start) { return lang.s("focus.history.yesterday") }
            return AppLocale.dateTime(start, dateStyle: .medium, timeStyle: .none)
        case .week:
            if calendar.isDate(start, equalTo: now,
                               toGranularity: .weekOfYear) { return lang.s("focus.history.thisWeek") }
            return String(format: lang.s("focus.history.weekOf"),
                          AppLocale.dateTime(start, dateStyle: .medium, timeStyle: .none))
        case .month:
            if calendar.isDate(start, equalTo: now, toGranularity: .month) { return lang.s("focus.history.thisMonth") }
            return AppLocale.month(start)
        }
    }

    /// Within a day, the time alone; within a week or a month, the day too.
    static func when(_ at: Date, _ grouping: FocusLog.Grouping) -> String {
        grouping == .day ? AppLocale.dateTime(at, dateStyle: .none, timeStyle: .short)
                         : AppLocale.dateTime(at, dateStyle: .short, timeStyle: .short)
    }
}
