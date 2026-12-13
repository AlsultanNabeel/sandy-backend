import SwiftUI

/// «ناسي»: the people Sandy knows from what he said of them. Each is read and changed on its sheet,
/// added with «+», or removed with a swipe, asked first with the system's dialog.
struct PeopleView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = PeopleStore()
    @State private var editing: PersonSheet?
    @State private var removing: Person?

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
                            Button(lang.s("people.remove"), role: .destructive) { removing = person }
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
        .confirmationDialog(lang.s("people.removeAsk"), isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible,
            presenting: removing) { person in
            Button(lang.s("people.remove"), role: .destructive) {
                Task { await store.remove(id: person.id, api: state.api) }
            }
        } message: { person in
            Text(person.name)
        }
        .sheet(item: $editing) { sheet in
            PersonEditSheet(sheet: sheet, store: store)
                .environmentObject(state)
                .environmentObject(lang)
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
        NavigationStack {
            Form {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
                }
                Section {
                    TextField(lang.s("people.name"), text: $name)
                    TextField(lang.s("people.relation"), text: $relation)
                    TextField(lang.s("people.work"), text: $work)
                }
                if !isAdd {
                    Section(lang.s("people.notes")) {
                        ForEach(notes.indices, id: \.self) { i in
                            Text(notes[i])
                        }
                        .onDelete { notes.remove(atOffsets: $0) }
                        TextField(lang.s("people.addNote"), text: $newNote)
                            .onSubmit(addNote)
                    }
                    if case .edit(let person) = sheet, let about = person.last?.about, !about.isEmpty {
                        Section(lang.s("people.lastTalked")) {
                            Text(about).foregroundColor(Theme.Colors.secondaryText)
                        }
                    }
                }
            }
            .navigationTitle(lang.s(isAdd ? "people.addTitle" : "people.editTitle"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("people.cancel")) { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("people.save")) { save() }
                        .disabled(saving || trimmedName.isEmpty)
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
        saving = true
        let change = PersonChange(name: trimmedName, relation: relation.trimmingCharacters(in: .whitespaces),
                                  work: work.trimmingCharacters(in: .whitespaces), notes: notes)
        Task {
            let id: String?
            if case .edit(let person) = sheet { id = person.id } else { id = nil }
            let kept = await store.save(change, id: id, api: state.api)
            saving = false
            if kept { dismiss() }
        }
    }
}
