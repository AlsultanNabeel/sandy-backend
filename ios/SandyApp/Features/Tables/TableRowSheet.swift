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
    @State private var texts: [String: String] = [:]
    @State private var days: [String: Date] = [:]
    @State private var stars: [String: Int] = [:]
    @State private var saving = false

    private static let isoDay: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    var body: some View {
        NavigationStack {
            Form {
                ForEach(table.fields) { f in
                    Section(f.name + (f.unit.map { " (\($0))" } ?? "")) { editor(f) }
                }
                if !store.notice.isEmpty {
                    Text(store.notice).foregroundColor(Theme.Colors.secondaryText)
                }
            }
            .navigationTitle(lang.s(row == nil ? "tables.addRow" : "tables.editRow"))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(lang.s("common.cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("common.save")) { Task { await save() } }.disabled(saving)
                }
            }
            .onAppear(perform: fill)
        }
    }

    @ViewBuilder
    private func editor(_ f: TableField) -> some View {
        switch f.type {
        case "number":
            TextField(f.name, text: binding(f.id)).keyboardType(.decimalPad)
        case "date":
            DatePicker(f.name, selection: Binding(get: { days[f.id] ?? Date() }, set: { days[f.id] = $0 }),
                       displayedComponents: .date)
        case "choice":
            Picker(f.name, selection: binding(f.id)) {
                Text("—").tag("")
                ForEach(f.options ?? [], id: \.self) { Text($0).tag($0) }
            }
        case "rating":
            HStack {
                ForEach(1...(f.max ?? 5), id: \.self) { n in
                    Image(systemName: n <= (stars[f.id] ?? 0) ? "star.fill" : "star")
                        .foregroundColor(Theme.Colors.accent)
                        .onTapGesture { stars[f.id] = n }
                        .accessibilityLabel(AppLocale.number(n))
                }
            }
        default:
            TextField(f.name, text: binding(f.id))
        }
    }

    private func binding(_ id: String) -> Binding<String> {
        Binding(get: { texts[id] ?? "" }, set: { texts[id] = $0 })
    }

    private func fill() {
        guard let row else { return }
        for f in table.fields {
            guard let value = row.values[f.id], value != .null else { continue }
            switch f.type {
            case "date":
                if case .string(let s) = value, let d = Self.isoDay.date(from: s) { days[f.id] = d }
            case "rating":
                stars[f.id] = Int(value.number ?? 0)
            case "number":
                if let n = value.number { texts[f.id] = n == n.rounded() ? String(Int(n)) : String(n) }
            default:
                texts[f.id] = TablesStore.plain(value)
            }
        }
    }

    /// What changed (a new row: what was filled), as the server reads it.
    private func values() -> [String: JSONValue] {
        var out: [String: JSONValue] = [:]
        for f in table.fields {
            switch f.type {
            case "date":
                if let d = days[f.id] { out[f.id] = .string(Self.isoDay.string(from: d)) }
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

    private func save() async {
        saving = true
        defer { saving = false }
        await store.save(table: table.id, row: row, values: values(), api: state.api)
        if store.notice.isEmpty { dismiss() }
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
        NavigationStack {
            Form {
                Section(lang.s("tables.name")) { TextField(lang.s("tables.name"), text: $name) }
                Section(lang.s("tables.fields")) {
                    ForEach($fields) { $f in
                        VStack(alignment: .leading) {
                            TextField(lang.s("tables.fieldName"), text: $f.name)
                            if f.fieldID == nil {
                                Picker(lang.s("tables.fieldType"), selection: $f.type) {
                                    ForEach(Self.types, id: \.self) { Text(lang.s("tables.type.\($0)")).tag($0) }
                                }
                                if f.type == "choice" {
                                    TextField(lang.s("tables.options"), text: $f.options)
                                }
                            } else {
                                Text(lang.s("tables.type.\(f.type)"))
                                    .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                            }
                        }
                        .swipeActions {
                            Button(role: .destructive) {
                                if f.fieldID == nil { fields.removeAll { $0.id == f.id } } else { dropping = f }
                            } label: { Label(lang.s("common.delete"), systemImage: "trash") }
                        }
                    }
                    Button(lang.s("tables.addField")) {
                        fields.append(Draft(fieldID: nil, name: "", type: "text", options: ""))
                    }
                }
                if !store.notice.isEmpty {
                    Text(store.notice).foregroundColor(Theme.Colors.secondaryText)
                }
                if table != nil {
                    Section {
                        Button(lang.s("tables.deleteTable"), role: .destructive) { askingDrop = true }
                    }
                }
            }
            .navigationTitle(lang.s(table == nil ? "tables.new" : "tables.fields"))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(lang.s("common.cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("common.save")) { Task { await save() } }
                        .disabled(saving || name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
            .onAppear(perform: fill)
            .confirmationDialog(lang.s("tables.dropFieldAsk"), isPresented: Binding(
                get: { dropping != nil }, set: { if !$0 { dropping = nil } }), titleVisibility: .visible) {
                Button(lang.s("common.delete"), role: .destructive) {
                    if let f = dropping { Task { await drop(f) } }
                }
            }
            .confirmationDialog(lang.s("tables.deleteTableAsk"), isPresented: $askingDrop, titleVisibility: .visible) {
                Button(lang.s("tables.deleteTable"), role: .destructive) {
                    Task {
                        if let table { await store.drop(table.id, api: state.api) }
                        dismiss()
                    }
                }
            }
        }
    }

    @State private var askingDrop = false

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
            .map { NewTableField(name: $0.name, type: $0.type, options: $0.type == "choice" ? options($0.options) : nil) }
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
