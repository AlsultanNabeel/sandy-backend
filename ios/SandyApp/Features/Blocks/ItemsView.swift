import SwiftUI

// MARK: - A list

/// One list, one screen: the line to add on top, the open ones, and the done ones folded
/// under «خلصوا ٣» with «فضّي». Habits have no done half: they are kept per day.
struct ItemsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var phase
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
                        if isHabits {
                            Button { open.setArchived(api: state.api, item, true) } label: {
                                Label(lang.s("blocks.archive"), systemImage: "archivebox")
                            }
                        }
                    }
            }
            if !open.archived.isEmpty {
                archivedFold.blockRow()
                if showDone { ForEach(open.archived) { archivedRow($0).blockRow() } }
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
                            save: { store.update(api: state.api, item,
                                                 $0.itemDraft(isHabit: isHabits, hasNotes: notes)) },
                            delete: { store.delete(api: state.api, item) }, dismiss: close)
        }
        .sheet(isPresented: $addingFull) {
            let notes = ListItem.listsWithNotes.contains(open.list)
            BlockAddSheet {
                BlockDetailCard(subject: .item(ListItem.blank(list: open.list), isHabit: isHabits, hasNotes: notes),
                                title: title, isNew: true, draft: BlockDraft(text: draft),
                                save: { new in
                                    draft = ""
                                    Task { await open.add(api: state.api,
                                                          new.itemDraft(isHabit: isHabits, hasNotes: notes)) }
                                }, dismiss: { addingFull = false })
            }
            .environmentObject(lang)
        }
        .task {
            await kinds.load(api: state.api)
            await load()
        }
        .pullToRefresh { await load() }
        .refreshOnReturn { await load() }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await load() }
        }
        // Back in the front: what was added elsewhere meanwhile shows.
        .onChange(of: phase) { _, now in
            if now == .active { Task { await load() } }
        }
    }

    private var title: String { (kinds.kind(kind.name, .list) ?? kind).label(lang.lang) }

    private func load() async {
        async let rows: Void = open.load(api: state.api)
        async let done: Void = isHabits ? () : closed.load(api: state.api)
        _ = await (rows, done)
    }

    /// The line that folds the done ones, or the habits he put away, with how many.
    private func foldButton(_ key: String, _ count: Int) -> some View {
        Button {
            Haptics.play(.selection)
            withAnimation(Animation.spring(response: 0.35).reduced) { showDone.toggle() }
        } label: {
            HStack(spacing: Theme.Spacing.xs) {
                Image(systemName: "chevron.forward")
                    .scaledFont(13, weight: .semibold)
                    .rotationEffect(.degrees(showDone ? 90 : 0))
                    .accessibilityHidden(true)
                Text(String(format: lang.s(key), AppLocale.number(count)))
                    .font(Theme.Typography.subheadline.weight(.semibold))
                    .contentTransition(.numericText(value: Double(count)))
            }
            .foregroundColor(Theme.Colors.secondaryText)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityAddTraits(showDone ? [.isSelected] : [])
    }

    private var archivedFold: some View {
        foldButton("blocks.archivedFolded", open.archived.count)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, Theme.Spacing.sm)
    }

    private func archivedRow(_ item: ListItem) -> some View {
        HStack(spacing: Theme.Spacing.sm) {
            Text(item.text)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.secondaryText)
            Spacer(minLength: 0)
            Button(lang.s("blocks.unarchive")) { open.setArchived(api: state.api, item, false) }
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.accent)
                .frame(minHeight: 44)
                .buttonStyle(PressScale())
        }
        .blockCard()
    }

    /// «خلصوا ٣»: tap to unfold; «فضّي» clears them off the list (kept with their dates).
    private var doneFold: some View {
        HStack(spacing: Theme.Spacing.sm) {
            foldButton("blocks.doneFolded", closed.items.count)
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
                          actions: actions(item, in: store, checked: checked))
    }

    private func actions(_ item: ListItem, in store: ItemsStore,
                         checked: Bool) -> [(name: String, run: () -> Void)] {
        var all: [(name: String, run: () -> Void)] = [
            (lang.s(checked ? "a11y.markOpen" : "a11y.markDone"), { store.toggle(api: state.api, item) }),
            (lang.s("a11y.delete"), { store.delete(api: state.api, item) }),
        ]
        if store.isHabits {
            all.append((lang.s("blocks.archive"), { store.setArchived(api: state.api, item, true) }))
        }
        return all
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
