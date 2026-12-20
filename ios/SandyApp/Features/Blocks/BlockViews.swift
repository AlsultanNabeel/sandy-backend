import SwiftUI

// The three generic screens: one for any list, one for reminders, one for the log.
// What makes "shopping" look like shopping comes from the kinds table, not from code.

/// Short, language-aware date for a row ("اليوم ٥:٣٠ م", "12 Oct").
enum BlockDate {
    static func text(_ iso: String?) -> String? {
        guard let iso, let date = NotificationManager.parseISOOrDay(iso) else { return nil }
        let style = Date.FormatStyle(date: .abbreviated, time: .shortened)
            .locale(AppLocale.current)
        return date.formatted(style)
    }
}

// MARK: - A list

/// One list, one screen: the line to add on top, the open ones, and the done ones folded
/// under «خلصوا ٣» with «فضّي». Habits have no done half: they are kept per day.
struct ItemsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var open: ItemsStore
    @StateObject private var closed: ItemsStore
    @State private var showDone = false
    @State private var draft = ""
    @State private var editing: ListItem?
    @State private var addingFull = false
    @State private var ticking: Set<String> = []
    private let kind: BlockKind

    init(kind: BlockKind) {
        self.kind = kind
        _open = StateObject(wrappedValue: ItemsStore(list: kind.name))
        _closed = StateObject(wrappedValue: ItemsStore(list: kind.name, done: true))
    }

    private var isHabits: Bool { open.isHabits }

    var body: some View {
        List {
            if !isHabits { addBar.blockRow() }
            BlockNotices(store: open).blockRow()
            if isHabits {
                HabitProgressLine(habits: open)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .blockRow()
                    .task { await LifeStatsStore.shared.load(api: state.api) }
            }
            if open.items.isEmpty && open.loading && !open.hasSnapshot {
                // First open, nothing on the phone yet: the rows' shapes until they come.
                SkeletonList().blockRow()
            } else if open.items.isEmpty && !open.loading {
                if closed.items.isEmpty {
                    LivelyEmptyState(line: lang.s("blocks.emptyList")).blockRow()
                } else {
                    Text(lang.s("blocks.allDone"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .blockRow()
                }
            }
            ForEach(open.ordered) { item in
                itemRow(item, in: open)
                    .blockRow()
                    .transition(.asymmetric(insertion: .opacity,
                                            removal: .move(edge: .leading).combined(with: .opacity)))
                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                        Button(role: .destructive) { open.delete(api: state.api, item) } label: {
                            Label(lang.s("blocks.delete"), systemImage: "trash")
                        }
                    }
            }
            if !isHabits && !closed.items.isEmpty {
                doneFold.blockRow()
                if showDone {
                    ForEach(closed.items) { item in
                        itemRow(item, in: closed)
                            .blockRow()
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button(role: .destructive) { closed.delete(api: state.api, item) } label: {
                                    Label(lang.s("blocks.delete"), systemImage: "trash")
                                }
                            }
                    }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced,
                   value: open.ordered.map(\.id) + (showDone ? closed.items.map(\.id) : [String(closed.items.count)]))
        .navigationTitle(title)
        .bubble(item: $editing) { item, close in
            let store = item.done ? closed : open
            let notes = ListItem.listsWithNotes.contains(item.list)
            BlockDetailCard(subject: .item(item, isHabit: isHabits, hasNotes: notes), title: title,
                            save: { store.update(api: state.api, item, $0.itemDraft(isHabit: isHabits, hasNotes: notes)) },
                            delete: { store.delete(api: state.api, item) }, dismiss: close)
        }
        .sheet(isPresented: $addingFull) {
            let notes = ListItem.listsWithNotes.contains(open.list)
            BlockAddSheet {
                BlockDetailCard(subject: .item(ListItem.blank(list: open.list), isHabit: isHabits, hasNotes: notes),
                                title: title, isNew: true, draft: BlockDraft(text: draft),
                                save: { new in
                                    draft = ""
                                    Task { await open.add(api: state.api, new.itemDraft(isHabit: isHabits, hasNotes: notes)) }
                                }, dismiss: { addingFull = false })
            }
            .environmentObject(lang)
        }
        .task {
            await kinds.load(api: state.api)
            await load()
        }
        .pullToRefresh { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await load() }
        }
    }

    private var title: String { (kinds.kind(kind.name, .list) ?? kind).label(lang.lang) }

    private func load() async {
        async let rows: Void = open.load(api: state.api)
        async let done: Void = isHabits ? () : closed.load(api: state.api)
        _ = await (rows, done)
    }

    /// «خلصوا ٣»: tap to unfold; «فضّي» clears them off the list (kept with their dates).
    private var doneFold: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Button {
                Haptics.play(.selection)
                withAnimation(Animation.spring(response: 0.35).reduced) { showDone.toggle() }
            } label: {
                HStack(spacing: Theme.Spacing.xs) {
                    Image(systemName: "chevron.forward")
                        .scaledFont(13, weight: .semibold)
                        .rotationEffect(.degrees(showDone ? 90 : 0))
                        .accessibilityHidden(true)
                    Text(String(format: lang.s("blocks.doneFolded"), AppLocale.number(closed.items.count)))
                        .font(Theme.Typography.subheadline.weight(.semibold))
                        .contentTransition(.numericText(value: Double(closed.items.count)))
                }
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(PressScale())
            .accessibilityAddTraits(showDone ? [.isSelected] : [])
            Spacer(minLength: 0)
            Button(lang.s("blocks.clearDone")) {
                Haptics.play(.selection)
                Task { await closed.hideDone(api: state.api) }
            }
            .font(Theme.Typography.subheadline)
            .foregroundColor(Theme.Colors.accent)
            .frame(minHeight: 44)
            .buttonStyle(PressScale())
        }
        .padding(.top, Theme.Spacing.sm)
    }

    private func itemRow(_ item: ListItem, in store: ItemsStore) -> some View {
        let checked = store.isHabits ? store.checkedToday[item.id] != nil : item.done
        let struck = item.done || ticking.contains(item.id)
        return HStack(spacing: Theme.Spacing.sm) {
            TickCircle(checked: checked, color: Theme.Kinds.color(kind.name),
                       ticking: Binding(get: { ticking.contains(item.id) },
                                        set: { if $0 { ticking.insert(item.id) } else { ticking.remove(item.id) } })) {
                store.toggle(api: state.api, item)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(item.text)
                    .font(Theme.Typography.body)
                    .foregroundColor(checked || struck ? Theme.Colors.secondaryText : Theme.Colors.primaryText)
                    .strikethrough(struck, color: Theme.Colors.tertiaryText)
                if let qty = item.quantity {
                    Label(String(format: lang.s("blocks.quantity"),
                                 [AppLocale.number(qty), item.unit].compactMap { $0 }.joined(separator: " ")),
                          systemImage: "number")
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                if item.done, let at = BlockDate.text(item.doneAt) {
                    Label(String(format: lang.s("blocks.doneOn"), at), systemImage: "checkmark")
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                if let due = BlockDate.text(item.due) {
                    Label(due, systemImage: item.repeatRule == nil ? "clock" : "repeat")
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                if let notes = item.notesShown {
                    Text(notes)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .lineLimit(2)
                }
                if store.isHabits, let plan = HabitPlan.text(item, lang: lang) {
                    Label(plan, systemImage: "calendar")
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            }
            Spacer(minLength: 0)
            if item.priority == "high" {
                Image(systemName: "flag.fill").foregroundColor(Theme.Colors.warn)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture { editing = item }
        .opacity(store.isHabits && checked ? 0.6 : 1)
        .blockCard()
        .rowAccessibility(label: A11yText.item(item),
                          value: lang.s(store.isHabits ? (checked ? "a11y.keptToday" : "a11y.notKeptToday")
                                                       : (checked ? "a11y.done" : "a11y.notDone")),
                          hint: lang.s("a11y.rowHint"), open: { editing = item },
                          actions: [
                              (lang.s(checked ? "a11y.markOpen" : "a11y.markDone"),
                               { store.toggle(api: state.api, item) }),
                              (lang.s("a11y.delete"), { store.delete(api: state.api, item) }),
                          ])
    }

    /// The line to add, on top: typed and sent, the row shows at once with «تراجع».
    private var addBar: some View {
        HStack(spacing: Theme.Spacing.xs) {
            TextField(lang.s("blocks.addPlaceholder"), text: $draft)
                .font(Theme.Typography.body)
                .submitLabel(.done)
                .onSubmit(submit)
                .padding(.horizontal, Theme.Spacing.md)
                .frame(minHeight: 44)
            if draft.trimmingCharacters(in: .whitespaces).isEmpty {
                // The full card: a time and a flag along with the text.
                Button { addingFull = true } label: {
                    Image(systemName: "calendar.badge.plus")
                        .scaledFont(Theme.Icon.md)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("blocks.addWithTime"))
            } else {
                Button(action: submit) {
                    Image(systemName: "arrow.up.circle.fill")
                        .scaledFont(Theme.Icon.lg)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("a11y.add"))
            }
        }
        .padding(.trailing, Theme.Spacing.xs)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(Theme.Colors.card))
        .animation(Animation.spring(response: 0.3).reduced, value: draft.isEmpty)
    }

    private func submit() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        Haptics.play(.selection)
        Task { await open.addWithUndo(api: state.api, text: text) }
    }
}

// MARK: - Reminders

struct SchedulesView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    @ObservedObject private var notifs = NotificationManager.shared
    @StateObject private var store: SchedulesStore
    @State private var adding = false
    @State private var editing: ScheduleItem?

    init(kind: String = "reminder") {
        _store = StateObject(wrappedValue: SchedulesStore(kind: kind))
    }

    private var title: String {
        store.kind == "reminder" ? lang.s("blocks.reminders")
            : kinds.kindOrBare(store.kind, .schedule).label(lang.lang)
    }

    var body: some View {
        VStack(spacing: 0) {
            BlockNotices(store: store)
            if store.kind == "reminder" {
                // Reminders ring as notifications: say so when they are off.
                PermissionCard(kind: .notifications)
                    .padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
                    .task { await Permissions.shared.refresh() }
            }
            if store.items.isEmpty && store.loading && !store.hasSnapshot {
                SkeletonList().padding(Theme.Spacing.md)
                Spacer()
            } else if store.items.isEmpty && !store.loading {
                Spacer()
                LivelyEmptyState(line: lang.s("blocks.emptyReminders"))
                Spacer()
            } else {
                List {
                    ForEach(store.items) { item in
                        row(item)
                            .blockRow()
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button(role: .destructive) { store.delete(api: state.api, item) } label: {
                                    Label(lang.s("blocks.delete"), systemImage: "trash")
                                }
                            }
                            .swipeActions(edge: .leading, allowsFullSwipe: true) {
                                if store.kind == "reminder" && (item.recurrence ?? "").isEmpty {
                                    Button { store.complete(api: state.api, item) } label: {
                                        Label(lang.s("blocks.markDone"), systemImage: "checkmark")
                                    }
                                    .tint(Theme.Colors.success)
                                }
                            }
                            .contextMenu { ReminderActions(store: store, item: item) { editing = item } }
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }
        }
        .navigationTitle(title)
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus.circle.fill") }
                    .accessibilityLabel(LanguageManager.shared.s("a11y.add"))
                    .accessibilityLabel(LanguageManager.shared.s("a11y.add"))
            }
        }
        .task {
            await kinds.load(api: state.api)
            await store.load(api: state.api)
        }
        .pullToRefresh { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        // A banner button (later / done / delete) changed one while this screen was open.
        .onChange(of: notifs.remindersChanged) { Task { await store.load(api: state.api) } }
        .sheet(isPresented: $adding) {
            BlockAddSheet {
                BlockDetailCard(subject: .reminder(ScheduleItem.blank(kind: store.kind),
                                                   allowRepeat: store.kind == "reminder"),
                                title: title, isNew: true,
                                save: { new in
                                    Task { _ = await store.add(api: state.api, text: new.trimmed, at: new.time ?? Date(),
                                                               recurrence: new.repeatRule.isEmpty ? nil : new.repeatRule,
                                                               alarm: new.alarm) }
                                }, dismiss: { adding = false })
            }
            .environmentObject(lang)
        }
        .bubble(item: $editing) { item, close in
            BlockDetailCard(subject: .reminder(item, allowRepeat: store.kind == "reminder"), title: title,
                            save: { new in
                                Task { _ = await store.update(api: state.api, item, text: new.trimmed,
                                                             at: new.time ?? Date(),
                                                             recurrence: new.repeatRule.isEmpty ? nil : new.repeatRule,
                                                             alarm: new.alarm) }
                            },
                            delete: { store.delete(api: state.api, item) }, dismiss: close)
        }
    }

    private func row(_ item: ScheduleItem) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            KindIcon(symbol: item.isAlarm ? "alarm.fill" : (item.recurrence ?? "").isEmpty ? "bell.fill" : "repeat",
                     color: Theme.Kinds.reminders)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.text).font(Theme.Typography.body).foregroundColor(Theme.Colors.primaryText)
                if let when = BlockDate.text(item.fireAt) {
                    Text(when).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                }
            }
            Spacer(minLength: 0)
        }
        .contentShape(Rectangle())
        .onTapGesture { editing = item }
        .blockCard()
        .rowAccessibility(label: [item.text, BlockDate.text(item.fireAt) ?? "",
                                  (item.recurrence ?? "").isEmpty ? "" : lang.s("a11y.repeats")]
                                    .filter { !$0.isEmpty }.joined(separator: lang.s("common.listSeparator")),
                          hint: lang.s("a11y.rowHint"), open: { editing = item },
                          actions: A11yText.reminderActions(item, store: store, api: state.api))
    }
}

/// Long-press menu on a reminder: later, done, edit, delete.
struct ReminderActions: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: SchedulesStore
    let item: ScheduleItem
    let edit: () -> Void

    var body: some View {
        Button { store.snooze(api: state.api, item, minutes: 15) } label: {
            Label(lang.s("blocks.quick.15"), systemImage: "clock.arrow.circlepath")
        }
        Button { store.snooze(api: state.api, item, minutes: 60) } label: {
            Label(lang.s("blocks.quick.hour"), systemImage: "clock.arrow.circlepath")
        }
        if (item.recurrence ?? "").isEmpty {
            Button { store.complete(api: state.api, item) } label: {
                Label(lang.s("blocks.markDone"), systemImage: "checkmark")
            }
        }
        Button(action: edit) { Label(lang.s("blocks.edit"), systemImage: "pencil") }
        Button(role: .destructive) { store.delete(api: state.api, item) } label: {
            Label(lang.s("blocks.delete"), systemImage: "trash")
        }
    }
}

// MARK: - The log (My life)

struct LogView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    @StateObject private var store: LogStore
    /// The My Life tab: the cards and search above the log.
    private let isLife: Bool

    init(kind: String? = nil, isLife: Bool = false) {
        _store = StateObject(wrappedValue: LogStore(kind: kind))
        self.isLife = isLife
    }
    @State private var adding = false
    @State private var editing: LogEntry?
    @State private var summary: String?
    @State private var summarizing = false
    @State private var search = ""
    @ObservedObject private var lifeStats = LifeStatsStore.shared
    @State private var spending: SpendingOpen?
    @State private var route: LifeRoute?
    /// My Life's search also looks in lists, reminders, people and tables.
    @StateObject private var lifeSearch = LifeSearchStore()

    private var query: String { search.trimmingCharacters(in: .whitespaces) }

    private var shown: [LogEntry] {
        // The server's hits for the search; offline, the phone's rows filtered.
        if let found = store.found {
            // The phone's copy of a row wins: an edit made since shows at once.
            return found.compactMap { hit in store.entries.first { $0.id == hit.id } ?? hit }
        }
        return query.isEmpty ? store.entries
                             : store.entries.filter { $0.text.localizedCaseInsensitiveContains(query) }
    }

    /// The rows by day, newest day first as they come; a row with no time goes under none.
    private var byDay: [LogDay] {
        var out: [LogDay] = []
        let cal = Calendar.current
        for entry in shown {
            let day = NotificationManager.parseISO(entry.at ?? "").map { cal.startOfDay(for: $0) }
            if let last = out.indices.last, out[last].day == day {
                out[last].entries.append(entry)
            } else {
                out.append(LogDay(day: day, entries: [entry]))
            }
        }
        return out
    }

    /// Asks the server for the search, a moment after typing stops.
    private func lookUp() async {
        guard !query.isEmpty else { store.found = nil; return }
        try? await Task.sleep(for: .milliseconds(350))
        guard !Task.isCancelled else { return }
        store.found = try? await state.api.entries(kind: store.kind, limit: 200, q: query)
    }

    private var title: String {
        if isLife { return lang.s("life.title") }
        return store.kind.map { kinds.kindOrBare($0, .log).label(lang.lang) } ?? lang.s("life.title")
    }

    var body: some View {
        List {
            if isLife {
                if query.isEmpty {
                    // The built-in page `life`: whatever he put above his cards (`LifePageCanvas`).
                    LifePageCanvas().blockRow()
                    LifeCards(stats: lifeStats.stats, projects: lifeStats.projects,
                              route: $route) { spending = SpendingOpen() }
                    Text(lang.s("life.log"))
                        .scaledFont(13, weight: .semibold)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .padding(.top, Theme.Spacing.md)
                        .accessibilityAddTraits(.isHeader)
                        .blockRow()
                } else {
                    LifeSearchResults(found: lifeSearch.found).blockRow()
                }
                filters.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
            BlockNotices(store: store).blockRow()
            if shown.isEmpty && store.loading && !store.hasSnapshot {
                SkeletonList().blockRow()
            } else if shown.isEmpty && !store.loading {
                LivelyEmptyState(line: lang.s("blocks.emptyLog")).blockRow()
            }
            ForEach(byDay) { group in
                if let day = group.day {
                    dayTitle(day).blockRow()
                }
                ForEach(group.entries) { entry in
                    row(entry)
                        .blockRow()
                        .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                            Button(role: .destructive) { store.delete(api: state.api, entry) } label: {
                                Label(lang.s("blocks.delete"), systemImage: "trash")
                            }
                        }
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        // Always shown: a search field that slides in on the same pull as the refresh
        // made the list jump.
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s(isLife ? "life.search" : "blocks.search"))
        .bubble(item: $spending) { _, close in SpendingCard(dismiss: close) }
        .navigationDestination(item: $route) { $0.destination }
        .navigationTitle(title)
        .toolbar {
            ToolbarItem(placement: .navigationBarLeading) { summaryMenu }
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus.circle.fill") }
            }
        }
        .task {
            await kinds.load(api: state.api)
            await store.load(api: state.api)
            if isLife { await lifeStats.load(api: state.api, withProjects: true) }
        }
        .pullToRefresh {
            async let rows: Void = store.load(api: state.api)
            async let numbers: Void = isLife ? lifeStats.load(api: state.api, withProjects: true) : ()
            _ = await (rows, numbers)
        }
        .onChange(of: store.kind) { Task { await store.load(api: state.api) } }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            lifeSearch.forget()
            Task { await store.load(api: state.api) }
        }
        .task(id: "\(query)|\(store.kind ?? "")") { await lookUp() }
        .task(id: isLife ? query : "") {
            guard isLife else { return }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            await lifeSearch.search(api: state.api, query, lists: kinds.lists.map(\.name))
        }
        .sheet(isPresented: $adding) {
            BlockAddSheet {
                BlockDetailCard(subject: .entry(LogEntry.blank(kind: store.kind ?? "note")), title: title,
                                isNew: true, logKinds: kinds.logKinds,
                                save: { new in
                                    Task { _ = await store.add(api: state.api, kind: new.kind, text: new.trimmed,
                                                               amount: new.expenseAmount, category: new.expenseCategory,
                                                               at: new.time) }
                                }, dismiss: { adding = false })
            }
            .environmentObject(lang)
        }
        .bubble(item: $editing) { entry, close in
            BlockDetailCard(subject: .entry(entry), title: kinds.kindOrBare(entry.kind, .log).label(lang.lang),
                            save: { new in
                                store.update(api: state.api, entry, text: new.trimmed, amount: new.expenseAmount,
                                             category: new.expenseCategory, at: new.time ?? Date())
                            },
                            delete: { store.delete(api: state.api, entry) }, dismiss: close)
        }
        .sheet(item: Binding(get: { summary.map(SummaryText.init) }, set: { summary = $0?.text })) { s in
            SummarySheet(text: s.text).environmentObject(lang)
        }
    }

    /// «اليوم», «مبارح», or the day's date (with the year when it is not this one).
    private func dayTitle(_ day: Date) -> some View {
        let cal = Calendar.current
        let text: String
        if cal.isDateInToday(day) {
            text = lang.s("blocks.detail.today")
        } else if cal.isDateInYesterday(day) {
            text = lang.s("blocks.detail.yesterday")
        } else {
            var style = Date.FormatStyle().weekday(.wide).day().month(.wide).locale(AppLocale.current)
            if !cal.isDate(day, equalTo: Date(), toGranularity: .year) { style = style.year() }
            text = day.formatted(style)
        }
        return Text(text)
            .font(Theme.Typography.subheadline.weight(.semibold))
            .foregroundColor(Theme.Colors.secondaryText)
            .padding(.top, Theme.Spacing.sm)
            .accessibilityAddTraits(.isHeader)
    }

    private var filters: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                chip(nil, title: lang.s("blocks.all"), icon: "square.grid.2x2")
                ForEach(kinds.logKinds) { k in chip(k.name, title: k.label(lang.lang), icon: k.icon) }
            }
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
        }
    }

    private func chip(_ name: String?, title: String, icon: String) -> some View {
        let on = store.kind == name
        return Button { store.kind = name } label: {
            Label(title, systemImage: icon)
                .font(Theme.Typography.caption)
                .padding(.horizontal, Theme.Spacing.md)
                .padding(.vertical, Theme.Spacing.sm)
                .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface.opacity(0.6)))
        }
        .buttonStyle(.plain)
    }

    private var summaryMenu: some View {
        Menu {
            ForEach(["today", "week", "month", "year"], id: \.self) { period in
                Button(lang.s("blocks.period." + period)) { summarize(period) }
            }
        } label: {
            if summarizing {
                LoadingDots()
            } else {
                Label(lang.s("blocks.summarize"), systemImage: "sparkles")
                    .labelStyle(.titleAndIcon)
                    .font(Theme.Typography.callout)
            }
        }
        .disabled(summarizing)
    }

    private func summarize(_ period: String) {
        summarizing = true
        Task {
            summary = (try? await state.api.summary(period: period)) ?? lang.s("blocks.errorLoad")
            summarizing = false
        }
    }

    private func row(_ entry: LogEntry) -> some View {
        let k = kinds.kind(entry.kind, .log)
        return HStack(alignment: .top, spacing: Theme.Spacing.md) {
            KindIcon(symbol: entry.kind == "expense" ? ExpenseCategory.icon(entry.category) : k?.icon ?? "circle",
                     color: Theme.Kinds.color(entry.kind))
            VStack(alignment: .leading, spacing: 2) {
                Text(entry.text).font(Theme.Typography.body).foregroundColor(Theme.Colors.primaryText)
                HStack(spacing: Theme.Spacing.sm) {
                    if let k { Text(k.label(lang.lang)) }
                    if let at = NotificationManager.parseISO(entry.at ?? "") {
                        Text(at.formatted(Date.FormatStyle(date: .omitted, time: .shortened)
                            .locale(AppLocale.current)))
                    }
                }
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            }
            Spacer(minLength: 0)
            if let amount = entry.amount {
                Text(amount.formatted(.number.precision(.fractionLength(0...2)).locale(AppLocale.current)))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.success)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture { editing = entry }
        .blockCard()
        .rowAccessibility(label: [k?.label(lang.lang) ?? "", entry.text,
                                  entry.amount.map { AppLocale.number($0) } ?? "",
                                  BlockDate.text(entry.at) ?? ""]
                                    .filter { !$0.isEmpty }.joined(separator: lang.s("common.listSeparator")),
                          hint: lang.s("a11y.rowHint"), open: { editing = entry },
                          actions: [(lang.s("a11y.delete"), { store.delete(api: state.api, entry) })])
    }
}

/// One day of the log.
private struct LogDay: Identifiable {
    let day: Date?
    var entries: [LogEntry]
    var id: String { day.map { String($0.timeIntervalSince1970) } ?? "none" }
}

private struct SummaryText: Identifiable {
    let text: String
    var id: String { text }
}

/// A summary Sandy wrote, as a card with her face on it.
private struct SummarySheet: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                HStack(spacing: Theme.Spacing.sm) {
                    SandyAvatar(size: 36, mood: .happy)
                    Text(lang.s("blocks.summaryTitle"))
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.secondaryText)
                    Spacer()
                    ShareLink(item: text) { Image(systemName: "square.and.arrow.up") }
                        .foregroundColor(Theme.Colors.accent)
                }
                Text(text)
                    .scaledFont(17, design: .rounded)
                    .lineSpacing(6)
                    .foregroundColor(Theme.Colors.primaryText)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
    }
}

/// «🔥 سلسلة ٥ أيام · ١٢ يوم التزام»: days on which every habit due was kept.
struct HabitProgressLine: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var habits: ItemsStore
    @ObservedObject private var stats = LifeStatsStore.shared

    var body: some View {
        let progress = stats.stats.habitProgress ?? HabitProgress(baseCommitted: 0, baseStreak: 0)
        let done = habits.todayComplete
        let streak = progress.streak(todayComplete: done)
        let committed = progress.committed(todayComplete: done)
        HStack(spacing: Theme.Spacing.sm) {
            Label(String(format: lang.s("blocks.habitStreak"), AppLocale.number(streak)), systemImage: "flame.fill")
                .foregroundColor(streak > 0 ? Theme.Colors.warn : Theme.Colors.tertiaryText)
            Text("·").foregroundColor(Theme.Colors.tertiaryText)
            Text(String(format: lang.s("blocks.habitCommitted"), AppLocale.number(committed)))
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .font(Theme.Typography.caption.weight(.semibold))
        .contentTransition(.numericText())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("a11y.habitProgress"),
                                   AppLocale.number(streak), AppLocale.number(committed)))
    }
}

// MARK: - Shared bits

/// Offline banner + Sandy's notice, the same on every block screen.
private struct BlockNotices: View {
    @ObservedObject var store: LoadableStore

    var body: some View {
        if store.offline {
            OfflineBanner().padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
        }
        if !store.notice.isEmpty {
            SandyNotice(store.notice, kind: .gentleWarning)
                .padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
        }
    }
}

extension View {
    /// A row on the block screens: flat, one card level, as tight as its 44-point tick allows.
    func blockCard() -> some View {
        padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(maxWidth: .infinity, minHeight: 52, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
    }

    /// A clear, separator-less list row with the block screens' insets.
    func blockRow() -> some View {
        listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Theme.Spacing.xs, leading: Theme.Spacing.md,
                                      bottom: Theme.Spacing.xs, trailing: Theme.Spacing.md))
    }
}

/// What the screen reader says for list rows, shared by the lists and Today.
@MainActor
enum A11yText {
    static func item(_ item: ListItem) -> String {
        let lang = LanguageManager.shared
        var parts = [item.text]
        if let qty = item.quantity {
            parts.append(String(format: lang.s("blocks.quantity"),
                                [AppLocale.number(qty), item.unit].compactMap { $0 }.joined(separator: " ")))
        }
        if let due = BlockDate.text(item.due) { parts.append(due) }
        if item.repeatRule != nil { parts.append(lang.s("a11y.repeats")) }
        if item.priority == "high" { parts.append(lang.s("a11y.important")) }
        return parts.joined(separator: lang.s("common.listSeparator"))
    }

    static func reminderActions(_ item: ScheduleItem, store: SchedulesStore,
                                api: APIClient) -> [(name: String, run: () -> Void)] {
        let lang = LanguageManager.shared
        var out: [(name: String, run: () -> Void)] = [
            (lang.s("a11y.snooze15"), { store.snooze(api: api, item, minutes: 15) }),
            (lang.s("a11y.snoozeHour"), { store.snooze(api: api, item, minutes: 60) }),
        ]
        if (item.recurrence ?? "").isEmpty {
            out.append((lang.s("a11y.markDone"), { store.complete(api: api, item) }))
        }
        out.append((lang.s("a11y.delete"), { store.delete(api: api, item) }))
        return out
    }
}
