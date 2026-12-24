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
                                    Task { _ = await store.add(api: state.api, text: new.trimmed,
                                                               at: new.time ?? Date(),
                                                               recurrence: new.repeatRule.isEmpty
                                                                   ? nil : new.repeatRule,
                                                               alarm: new.alarm) }
                                }, dismiss: { adding = false })
            }
            .environmentObject(lang)
        }
        .bubble(item: $editing) { item, close in
            BlockDetailCard(subject: .reminder(item, allowRepeat: store.kind == "reminder"), title: title,
                            save: { new in
                                Task { _ = await store.update(api: state.api, item, new.reminderEdit) }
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
