import SwiftUI

// MARK: - A list

/// One list, one screen: the open ones, the done ones folded under «خلصوا ٣» with «فضّي», and the
/// line to add at the bottom. Habits have no done half: they are kept per day.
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
    @FocusState private var typing: Bool
    private let kind: BlockKind

    init(kind: BlockKind) {
        self.kind = kind
        _open = StateObject(wrappedValue: ItemsStore(list: kind.name))
        _closed = StateObject(wrappedValue: ItemsStore(list: kind.name, done: true))
    }

    private var isHabits: Bool { open.isHabits }

    var body: some View {
        SandyList {
            BlockNotices(store: open)
            if isHabits {
                HabitProgressLine(habits: open)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .task { await LifeStatsStore.shared.load(api: state.api) }
            }
            if open.items.isEmpty && open.loading && !open.hasSnapshot {
                // First open, nothing on the phone yet: the rows' shapes until they come.
                SkeletonList()
            } else if open.items.isEmpty && !open.loading {
                if closed.items.isEmpty {
                    EmptyStage(line: lang.s("blocks.emptyList"))
                } else {
                    QuietNote(lang.s("blocks.allDone"))
                }
            }
            ForEach(open.ordered) { item in
                itemRow(item, in: open)
                    .transition(.asymmetric(insertion: .opacity,
                                            removal: .move(edge: .leading).combined(with: .opacity)))
                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                        Button(role: .destructive) { open.delete(api: state.api, item) } label: {
                            Label(lang.s("blocks.delete"), systemImage: "trash")
                        }
                        .tint(Theme.Colors.deep)
                        if isHabits {
                            Button { open.setArchived(api: state.api, item, true) } label: {
                                Label(lang.s("blocks.archive"), systemImage: "archivebox")
                            }
                        }
                    }
            }
            if !open.archived.isEmpty {
                archivedFold
                if showDone { ForEach(open.archived) { archivedRow($0) } }
            }
            if !isHabits && !closed.items.isEmpty {
                doneFold
                if showDone {
                    ForEach(closed.items) { item in
                        itemRow(item, in: closed)
                            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                                Button(role: .destructive) { closed.delete(api: state.api, item) } label: {
                                    Label(lang.s("blocks.delete"), systemImage: "trash")
                                }
                                .tint(Theme.Colors.deep)
                            }
                    }
                }
            }
        }
        // The line to add stands under the list, by the thumb.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !isHabits {
                addBar
                    .padding(.horizontal, Theme.Spacing.lg)
                    .padding(.vertical, Theme.Spacing.sm)
                    .background(Theme.Colors.home.ignoresSafeArea(edges: .bottom))
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .animation(Animation.sandy.reduced,
                   value: open.ordered.map(\.id) + (showDone ? closed.items.map(\.id) : [String(closed.items.count)]))
        .navigationTitle(title)
        .smallSheet(item: $editing) { item, close in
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
                    .symbol(13)
                    .rotationEffect(.degrees(showDone ? 90 : 0))
                    .accessibilityHidden(true)
                Text(String(format: lang.s(key), AppLocale.number(count)))
                    .font(Theme.Typography.label)
                    .contentTransition(.numericText(value: Double(count)))
            }
            .foregroundColor(Theme.Colors.quiet)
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
        SandyRow(title: item.text, dimmed: true) {
            Button(lang.s("blocks.unarchive")) { open.setArchived(api: state.api, item, false) }
                .buttonStyle(.sandy(.link, wide: false))
        }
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
            .buttonStyle(.sandy(.link, wide: false))
        }
        .padding(.top, Theme.Spacing.sm)
    }

    private func itemRow(_ item: ListItem, in store: ItemsStore) -> some View {
        let checked = store.isHabits ? store.checkedToday[item.id] != nil : item.done
        let struck = item.done || ticking.contains(item.id)
        return HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            TickBox(checked: checked,
                    ticking: Binding(get: { ticking.contains(item.id) },
                                     set: { if $0 { ticking.insert(item.id) } else { ticking.remove(item.id) } })) {
                store.toggle(api: state.api, item)
            }
            .padding(.leading, -10)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.text)
                    .foregroundColor(checked || struck ? Theme.Colors.quiet : Theme.Colors.text)
                    .strikethrough(struck, color: Theme.Colors.quiet)
                ForEach(details(item, in: store), id: \.self) { line in
                    Text(line).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet).lineLimit(2)
                }
            }
            .frame(minHeight: 44)
            Spacer(minLength: 0)
            if let qty = item.quantity {
                RowValue(text: [AppLocale.number(qty), item.unit].compactMap { $0 }.joined(separator: " "))
                    .frame(minHeight: 44)
            }
            if item.priority == "high" {
                Image(systemName: "flag").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.ice)
                    .frame(minHeight: 44)
            }
        }
        .contentShape(Rectangle())
        .onTapGesture { editing = item }
        .rowAccessibility(label: A11yText.item(item),
                          value: lang.s(store.isHabits ? (checked ? "a11y.keptToday" : "a11y.notKeptToday")
                                                       : (checked ? "a11y.done" : "a11y.notDone")),
                          hint: lang.s("a11y.rowHint"), open: { editing = item },
                          actions: actions(item, in: store, checked: checked))
    }

    /// What there is to say under a row: when it was done or is due, his note, a habit's days.
    private func details(_ item: ListItem, in store: ItemsStore) -> [AttributedString] {
        let done = item.done ? BlockDate.text(item.doneAt).map { String(format: lang.s("blocks.doneOn"), $0) } : nil
        let plan = store.isHabits ? HabitPlan.text(item, lang: lang) : nil
        return [done.map { AttributedString($0) }, BlockDate.text(item.due).map { AttributedString($0) },
                item.notesShown, plan.map { AttributedString($0) }].compactMap { $0 }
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

    /// The line to add: typed and sent, the row shows at once with «تراجع».
    private var addBar: some View {
        HStack(spacing: Theme.Spacing.xs) {
            TextField(lang.s("blocks.addPlaceholder"), text: $draft)
                .focused($typing)
                .submitLabel(.done)
                .onSubmit(submit)
                .frame(minHeight: 44)
            if draft.trimmingCharacters(in: .whitespaces).isEmpty {
                // The full card: a time and a flag along with the text.
                Button { addingFull = true } label: {
                    Image(systemName: "calendar.badge.plus")
                        .symbol(Theme.Icon.md)
                        .foregroundColor(Theme.Colors.ice)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(lang.s("blocks.addWithTime"))
            } else {
                Button(action: submit) { Image(systemName: "plus").roundButton(true) }
                    .accessibilityLabel(lang.s("a11y.add"))
            }
        }
        .buttonStyle(PressScale())
        .writingField(typing)
    }

    private func submit() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        draft = ""
        Haptics.play(.selection)
        Task { await open.addWithUndo(api: state.api, text: text) }
    }
}
