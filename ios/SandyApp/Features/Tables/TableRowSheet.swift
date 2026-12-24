import SwiftUI

/// A row's editor, one control per field type: text, a number (read in either digits), a day,
/// a choice of its options, and stars. The server checks every value and its refusal is shown
/// in his language.
struct TableRowSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: TablesStore
    let table: SandyTable
    let row: TableRow?
    @State private var draft: RowDraft
    @State private var saving = false

    init(store: TablesStore, table: SandyTable, row: TableRow?) {
        self.store = store
        self.table = table
        self.row = row
        _draft = State(initialValue: RowDraft(table: table, row: row))
    }

    var body: some View {
        SandySheet(title: lang.s(row == nil ? "tables.addRow" : "tables.editRow"),
                   action: SheetAction(title: lang.s("common.save"), busy: saving) { Task { await save() } },
                   detents: [.large]) {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            ForEach(table.fields) { f in
                SheetSection(title: f.name + (f.unit.map { " (\($0))" } ?? "")) { editor(f) }
            }
        }
    }

    @ViewBuilder
    private func editor(_ f: TableField) -> some View {
        switch f.type {
        case "number":
            TextField(f.name, text: binding(f.id)).keyboardType(.decimalPad).sheetField()
        case "date":
            HStack(spacing: Theme.Spacing.sm) {
                if let day = draft.days[f.id] {
                    DatePicker(f.name, selection: Binding(get: { day }, set: { draft.days[f.id] = $0 }),
                               displayedComponents: .date)
                        .labelsHidden()
                        .tint(Theme.Colors.accent)
                    Button { draft.days[f.id] = nil } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundColor(Theme.Colors.tertiaryText)
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(PressScale())
                    .accessibilityLabel(lang.s("tables.noDate"))
                } else {
                    Button { draft.days[f.id] = Date() } label: {
                        Label(lang.s("tables.setDate"), systemImage: "calendar")
                            .font(Theme.Typography.callout)
                            .foregroundColor(Theme.Colors.primaryText)
                            .frame(minHeight: 44)
                    }
                    .buttonStyle(PressScale())
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        case "choice":
            ChipWrap(spacing: Theme.Spacing.sm) {
                ForEach(f.options ?? [], id: \.self) { option in
                    let on = draft.texts[f.id] == option
                    Button {
                        Haptics.play(.selection)
                        draft.texts[f.id] = on ? "" : option
                    } label: {
                        Text(option)
                            .font(Theme.Typography.callout)
                            .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                            .padding(.horizontal, Theme.Spacing.md)
                            .frame(minHeight: 44)
                            .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface))
                    }
                    .buttonStyle(PressScale())
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
        case "rating":
            HStack(spacing: 0) {
                ForEach(1...(f.max ?? 5), id: \.self) { n in
                    Button {
                        Haptics.play(.selection)
                        draft.stars[f.id] = n
                    } label: {
                        Image(systemName: n <= (draft.stars[f.id] ?? 0) ? "star.fill" : "star")
                            .scaledFont(22)
                            .foregroundColor(n <= (draft.stars[f.id] ?? 0)
                                             ? Theme.Kinds.shopping : Theme.Colors.tertiaryText)
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(PressScale())
                    .accessibilityLabel(AppLocale.number(n))
                    .accessibilityAddTraits(n == draft.stars[f.id] ? .isSelected : [])
                }
            }
        default:
            TextField(f.name, text: binding(f.id), axis: .vertical).lineLimit(1...4).sheetField()
        }
    }

    private func binding(_ id: String) -> Binding<String> {
        Binding(get: { draft.texts[id] ?? "" }, set: { draft.texts[id] = $0 })
    }

    private func save() async {
        saving = true
        defer { saving = false }
        let changes = draft.changes()
        if row != nil && changes.isEmpty { dismiss(); return }
        await store.save(table: table.id, row: row, values: changes, api: state.api)
        if store.notice.isEmpty { dismiss() }
    }
}

/// What the row's sheet holds, and what of it he changed. A new row's days start at today, as
/// the sheet shows them; taking one off leaves it empty.
@MainActor
struct RowDraft {
    var texts: [String: String] = [:]
    var days: [String: Date] = [:]
    var stars: [String: Int] = [:]
    private let table: SandyTable
    private var opened: [String: JSONValue] = [:]

    init(table: SandyTable, row: TableRow?, now: Date = Date()) {
        self.table = table
        guard let row else {
            for f in table.fields where f.type == "date" { days[f.id] = now }
            return
        }
        for f in table.fields {
            guard let value = row.values[f.id], value != .null else { continue }
            switch f.type {
            case "date":
                if case .string(let s) = value, let d = TablesStore.isoDay.date(from: s) { days[f.id] = d }
            case "rating":
                stars[f.id] = Int(value.number ?? 0)
            case "number":
                if let n = value.number { texts[f.id] = n == n.rounded() ? String(Int(n)) : String(n) }
            default:
                texts[f.id] = TablesStore.plain(value)
            }
        }
        opened = values()
    }

    /// What changed since the sheet opened (a new row: what is filled), so a field Sandy changed
    /// meanwhile is not written back.
    func changes() -> [String: JSONValue] {
        let now = values()
        var out = now.filter { opened[$0.key] != $0.value }
        for id in opened.keys where now[id] == nil { out[id] = .null }
        return out
    }

    /// Everything filled, as the server reads it.
    private func values() -> [String: JSONValue] {
        var out: [String: JSONValue] = [:]
        for f in table.fields {
            switch f.type {
            case "date":
                if let d = days[f.id] { out[f.id] = .string(TablesStore.isoDay.string(from: d)) }
            case "rating":
                if let n = stars[f.id] { out[f.id] = .number(Double(n)) }
            case "number":
                guard let text = texts[f.id] else { continue }
                // Read here in either digits; what is not a number goes as typed, for the
                // server to refuse in his language.
                out[f.id] = Digits.number(text).map(JSONValue.number) ?? .string(text)
            default:
                if let text = texts[f.id] { out[f.id] = .string(text) }
            }
        }
        return out
    }
}

/// A new table's name and fields, or an existing one's: renamed, a field added, renamed or
/// removed (asked first: its values go with it).
struct TableSchemaSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: TablesStore
    let table: SandyTable?
    @State private var name = ""
    @State private var fields: [Draft] = []
    @State private var dropping: Draft?
    @State private var saving = false

    struct Draft: Identifiable, Hashable {
        let id = UUID()
        var fieldID: String?
        var name: String
        var type: String
        var options: String
    }

    private static let types = ["text", "number", "date", "choice", "rating"]

    var body: some View {
        SandySheet(title: lang.s(table == nil ? "tables.new" : "tables.fields"),
                   action: SheetAction(title: lang.s("common.save"),
                                       enabled: !name.trimmingCharacters(in: .whitespaces).isEmpty,
                                       busy: saving) { Task { await save() } },
                   detents: [.large]) {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            SheetSection(title: lang.s("tables.name")) {
                TextField(lang.s("tables.name"), text: $name)
                    .font(Theme.Typography.title)
                    .sheetField()
            }
            SheetSection(title: lang.s("tables.fields")) {
                ForEach($fields) { $f in fieldRow($f) }
                Button {
                    Haptics.play(.selection)
                    withAnimation(Animation.spring(response: 0.35, dampingFraction: 0.85).reduced) {
                        fields.append(Draft(fieldID: nil, name: "", type: "text", options: ""))
                    }
                } label: {
                    Label(lang.s("tables.addField"), systemImage: "plus")
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.primaryText)
                        .padding(.horizontal, Theme.Spacing.md)
                        .frame(minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.surface))
                }
                .buttonStyle(PressScale())
            }
            if let table {
                Button {
                    // At once, with «تراجع» on the bar (`TablesStore.drop`).
                    store.drop(table, api: state.api)
                    dismiss()
                } label: {
                    Label(lang.s("tables.deleteTable"), systemImage: "trash")
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.danger)
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(PressScale())
            }
        }
        .onAppear(perform: fill)
        // Its values go with it, and one step back may not bring the field: asked first.
        .bubble(item: $dropping) { f, close in
            ConfirmCard(title: lang.s("tables.dropFieldAsk"), note: f.name.isEmpty ? nil : f.name,
                        action: lang.s("common.delete"), dismiss: close) {
                Task { await drop(f) }
            }
        }
    }

    private func fieldRow(_ f: Binding<Draft>) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("tables.fieldName"), text: f.name)
                if f.wrappedValue.fieldID != nil {
                    Text(lang.s("tables.type.\(f.wrappedValue.type)"))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
                Button {
                    let draft = f.wrappedValue
                    if draft.fieldID == nil {
                        withAnimation(Animation.spring(response: 0.35, dampingFraction: 0.85).reduced) {
                            fields.removeAll { $0.id == draft.id }
                        }
                    } else { dropping = draft }
                } label: {
                    Image(systemName: "minus.circle")
                        .scaledFont(Theme.Icon.md)
                        .foregroundColor(Theme.Colors.danger)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(lang.s("common.delete"))
            }
            .sheetField()
            if f.wrappedValue.fieldID == nil {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Theme.Spacing.xs) {
                        ForEach(Self.types, id: \.self) { type in
                            let on = f.wrappedValue.type == type
                            Button { f.wrappedValue.type = type } label: {
                                Text(lang.s("tables.type.\(type)"))
                                    .font(Theme.Typography.caption.weight(.semibold))
                                    .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                                    .padding(.horizontal, Theme.Spacing.md)
                                    .frame(minHeight: 44)
                                    .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface))
                            }
                            .buttonStyle(PressScale())
                            .accessibilityAddTraits(on ? .isSelected : [])
                        }
                    }
                }
                if f.wrappedValue.type == "choice" {
                    TextField(lang.s("tables.options"), text: f.options).sheetField()
                }
            }
        }
    }

    private func fill() {
        guard let table, fields.isEmpty else { return }
        name = table.name
        fields = table.fields.map {
            Draft(fieldID: $0.id, name: $0.name, type: $0.type,
                  options: ($0.options ?? []).joined(separator: lang.s("common.listSeparator")))
        }
    }

    private func options(_ text: String) -> [String]? {
        let parts = text.split(whereSeparator: { ",،".contains($0) })
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        return parts.isEmpty ? nil : parts
    }

    private func newFields() -> [NewTableField] {
        fields.filter { $0.fieldID == nil && !$0.name.trimmingCharacters(in: .whitespaces).isEmpty }
            .map { NewTableField(name: $0.name, type: $0.type,
                                 options: $0.type == "choice" ? options($0.options) : nil) }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        guard let table else {
            if await store.create(name: name, fields: newFields(), api: state.api) != nil { dismiss() }
            return
        }
        let renamed = fields.compactMap { d -> TableChange.FieldRename? in
            guard let id = d.fieldID, let was = table.fields.first(where: { $0.id == id }),
                  was.name != d.name, !d.name.isEmpty else { return nil }
            return TableChange.FieldRename(field: id, name: d.name)
        }
        let added = newFields()
        let change = TableChange(rename: name == table.name ? nil : name,
                                 addFields: added.isEmpty ? nil : added,
                                 renameFields: renamed.isEmpty ? nil : renamed, dropFields: nil)
        if change.rename == nil && change.addFields == nil && change.renameFields == nil {
            dismiss()
            return
        }
        if await store.change(table.id, change, api: state.api) { dismiss() }
    }

    private func drop(_ f: Draft) async {
        guard let table, let id = f.fieldID else { return }
        let change = TableChange(rename: nil, addFields: nil, renameFields: nil, dropFields: [id])
        if await store.change(table.id, change, api: state.api) {
            fields.removeAll { $0.id == f.id }
        }
    }
}
