import SwiftUI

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
        SandyList {
            BlockNotices(store: store)
            if store.kind == "reminder" {
                // Reminders ring as notifications: say so when they are off.
                PermissionCard(kind: .notifications)
                    .task { await Permissions.shared.refresh() }
            }
            if store.items.isEmpty && store.loading && !store.hasSnapshot {
                SkeletonList()
            } else if store.items.isEmpty && !store.loading {
                EmptyStage(line: lang.s("blocks.emptyReminders"))
            }
            ForEach(days, id: \.name) { day in
                SandySection(day.name) {
                    CardRows(day.items) { item in
                        ReminderRow(item: item, store: store) { editing = item }
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button(role: .destructive) { store.delete(api: state.api, item) } label: {
                                    Label(lang.s("blocks.delete"), systemImage: "trash")
                                }
                                .tint(Theme.Colors.deep)
                            }
                            .swipeActions(edge: .leading, allowsFullSwipe: true) {
                                if store.kind == "reminder" && (item.recurrence ?? "").isEmpty {
                                    Button { store.complete(api: state.api, item) } label: {
                                        Label(lang.s("blocks.markDone"), systemImage: "checkmark")
                                    }
                                    .tint(Theme.Colors.body)
                                }
                            }
                            .contextMenu { ReminderActions(store: store, item: item) { editing = item } }
                    }
                }
            }
        }
        .navigationTitle(title)
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("a11y.add"))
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
                                    let edit = new.reminderEdit
                                    Task { _ = await store.add(api: state.api, text: edit.text, at: edit.at,
                                                               recurrence: edit.recurrence, alarm: edit.alarm) }
                                }, dismiss: { adding = false })
            }
            .environmentObject(lang)
        }
        .smallSheet(item: $editing) { item, close in
            BlockDetailCard(subject: .reminder(item, allowRepeat: store.kind == "reminder"), title: title,
                            save: { new in
                                Task { _ = await store.update(api: state.api, item, new.reminderEdit) }
                            },
                            delete: { store.delete(api: state.api, item) },
                            finish: store.kind == "reminder" && (item.recurrence ?? "").isEmpty
                                ? { store.complete(api: state.api, item) } : nil,
                            dismiss: close)
        }
    }

    /// The reminders by the day they come: «اليوم», «بكرا», then the date.
    private var days: [(name: String, items: [ScheduleItem])] {
        var out: [(name: String, items: [ScheduleItem])] = []
        for item in store.items {
            let name = NotificationManager.parseISO(item.fireAt).map { TimeWords.day($0) } ?? ""
            if out.last?.name == name { out[out.count - 1].items.append(item) } else { out.append((name, [item])) }
        }
        return out
    }
}

/// One reminder on its day: ticked when it is done, with its time; one that repeats has nothing to
/// tick, nor has a message on its way to him.
private struct ReminderRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let item: ScheduleItem
    @ObservedObject var store: SchedulesStore
    let open: () -> Void
    @State private var ticking = false

    var body: some View {
        let repeats = !(item.recurrence ?? "").isEmpty
        TickRow(text: item.text, icon: store.kind != "reminder" ? "envelope" : repeats ? "repeat" : nil,
                ticking: $ticking, tick: { store.complete(api: state.api, item) }, open: open, end: {
            RowMarks(time: NotificationManager.parseISO(item.fireAt).map(DayRow.time), alarm: item.isAlarm)
        })
        .rowAccessibility(label: [item.text, BlockDate.text(item.fireAt) ?? "", repeats ? lang.s("a11y.repeats") : ""]
                            .filter { !$0.isEmpty }.joined(separator: lang.s("common.listSeparator")),
                          hint: lang.s("a11y.rowHint"), open: open,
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
