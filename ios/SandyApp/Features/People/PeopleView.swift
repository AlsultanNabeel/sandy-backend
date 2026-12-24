import SwiftUI

/// «ناسي»: the people Sandy knows from what he said of them. Each is read and changed on its sheet,
/// added with «+», or removed with a swipe, with «تراجع» on the bar.
struct PeopleView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = PeopleStore()
    @State private var editing: PersonSheet?

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            Section {
                if store.people.isEmpty && !store.loading {
                    Text(lang.s("people.empty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.people) { person in
                    row(person)
                        .contentShape(Rectangle())
                        .onTapGesture { editing = .edit(person) }
                        .accessibilityAddTraits(.isButton)
                        .swipeActions(edge: .trailing) {
                            Button(lang.s("people.remove"), role: .destructive) { store.remove(person, api: state.api) }
                        }
                }
            } footer: {
                if !store.people.isEmpty {
                    Text(String(format: lang.s("people.count"), number(store.people.count), number(store.max)))
                }
            }
        }
        .overlay { if store.loading && store.people.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("people.title"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { editing = .add } label: { Image(systemName: "plus") }
                    .accessibilityLabel(lang.s("people.add"))
            }
        }
        .sheet(item: $editing) { sheet in
            PersonEditSheet(sheet: sheet, store: store)
                .environmentObject(state)
                .environmentObject(lang)
                .undoOverlay(bottom: Theme.Spacing.md)
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func row(_ person: Person) -> some View {
        HStack(alignment: .top, spacing: Theme.Spacing.md) {
            KindIcon(symbol: "person.fill", color: Theme.Kinds.people)
            details(person)
        }
        .accessibilityElement(children: .combine)
    }

    private func details(_ person: Person) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(person.name)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
            if !person.line.isEmpty {
                Text(person.line)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            // His newest note, from the same notes his file shows: nothing here that the file lacks.
            if let note = person.notes.last {
                Text(note)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .lineLimit(2)
            }
        }
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}

/// A new person, or one person's sheet, before it is kept.
enum PersonSheet: Identifiable {
    case add
    case edit(Person)

    var id: String {
        switch self {
        case .add: return "add"
        case .edit(let person): return person.id
        }
    }
}

/// Name, who they are to him, their work and his notes, as they will be kept: the screen is his own.
private struct PersonEditSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let sheet: PersonSheet
    @ObservedObject var store: PeopleStore
    @State private var name = ""
    @State private var relation = ""
    @State private var work = ""
    @State private var notes: [String] = []
    @State private var newNote = ""
    @State private var saving = false

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        SandySheet(title: lang.s(isAdd ? "people.addTitle" : "people.editTitle"),
                   action: SheetAction(title: lang.s("people.save"), enabled: !trimmedName.isEmpty,
                                       busy: saving, run: save),
                   detents: isAdd ? [.medium, .large] : [.large]) {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            VStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("people.name"), text: $name).sheetField()
                TextField(lang.s("people.relation"), text: $relation).sheetField()
                TextField(lang.s("people.work"), text: $work).sheetField()
            }
            if !isAdd {
                SheetSection(title: lang.s("people.notes")) {
                    ForEach(Array(notes.enumerated()), id: \.offset) { i, note in
                        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                            Text(note)
                                .font(Theme.Typography.body)
                                .foregroundColor(Theme.Colors.primaryText)
                                .frame(maxWidth: .infinity, alignment: .leading)
                            Button { removeNote(at: i) } label: {
                                Image(systemName: "minus.circle.fill")
                                    .foregroundColor(Theme.Colors.tertiaryText)
                                    .frame(minWidth: 44, minHeight: 44)
                            }
                            .buttonStyle(PressScale())
                            .accessibilityLabel(lang.s("a11y.delete"))
                        }
                        .padding(.leading, Theme.Spacing.md)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                            .fill(Theme.Colors.surface))
                        .transition(.move(edge: .leading).combined(with: .opacity))
                    }
                    TextField(lang.s("people.addNote"), text: $newNote)
                        .submitLabel(.done)
                        .onSubmit(addNote)
                        .sheetField()
                }
                .animation(Animation.spring(response: 0.35).reduced, value: notes)
                if case .edit(let person) = sheet, let about = person.last?.about, !about.isEmpty {
                    SheetSection(title: lang.s("people.lastTalked")) {
                        Text(about)
                            .font(Theme.Typography.body)
                            .foregroundColor(Theme.Colors.secondaryText)
                    }
                }
            }
        }
        .onAppear {
            if case .edit(let person) = sheet {
                name = person.name
                relation = person.relation
                work = person.work
                notes = person.notes
            }
            store.clearNotice()
        }
    }

    /// A note taken off at once; «تراجع» puts it back where it was (kept on «احفظ»).
    private func removeNote(at index: Int) {
        guard notes.indices.contains(index) else { return }
        let note = notes.remove(at: index)
        Haptics.play(.selection)
        UndoCenter.shared.offer(String(format: lang.s("blocks.deletedToast"), note), icon: "trash",
                                undo: { notes.insert(note, at: min(index, notes.count)) })
    }

    private var isAdd: Bool {
        if case .add = sheet { return true }
        return false
    }

    private func addNote() {
        let note = newNote.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !note.isEmpty else { return }
        notes.append(note)
        newNote = ""
    }

    private func save() {
        addNote()
        UndoCenter.shared.commitNow()   // the removed note's «undo» has nothing to change once it is saved
        saving = true
        let change = PersonChange(name: trimmedName, relation: relation.trimmingCharacters(in: .whitespaces),
                                  work: work.trimmingCharacters(in: .whitespaces), notes: notes)
        Task {
            let id: String?
            if case .edit(let person) = sheet { id = person.id } else { id = nil }
            let kept = await store.save(change, id: id, api: state.api)
            saving = false
            if kept {
                Haptics.play(.success)
                dismiss()
            }
        }
    }
}
