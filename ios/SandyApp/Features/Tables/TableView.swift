import SwiftUI

/// His tables in «حياتي»: one card each (its name and how many rows), and a card for a new one.
struct TablesCards: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = TablesStore()
    @State private var making = false

    var body: some View {
        Group {
            ForEach(store.tables) { t in
                NavigationLink { TableView(store: store, tableID: t.id) } label: {
                    TableCard(icon: "tablecells", title: t.name,
                              detail: String(format: lang.s("tables.rows"), AppLocale.number(t.rows)))
                }
                .buttonStyle(.plain)
            }
            Button { making = true } label: {
                TableCard(icon: "plus.rectangle.on.rectangle", title: lang.s("tables.new"), detail: "")
            }
            .buttonStyle(.plain)
        }
        .task { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .sandyTablesChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        .sheet(isPresented: $making) {
            TableSchemaSheet(store: store, table: nil).environmentObject(lang)
        }
    }
}

private struct TableCard: View {
    let icon: String
    let title: String
    let detail: String

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.accent)
            Text(title)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
            if !detail.isEmpty {
                Text(detail).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
            }
        }
        .frame(width: 84 * DisplaySettings.shared.elementScale, alignment: .leading)
        .padding(Theme.Spacing.sm + 2)
        .liquidGlass(cornerRadius: 16)
        .accessibilityElement(children: .combine)
    }
}

/// One table: its rows with the naming field first, a search, a sort by any field, and its
/// row sheet, fields, file and versions.
struct TableView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: TablesStore
    let tableID: String
    @State private var search = ""
    @State private var sortField: String?
    @State private var sortDown = false
    @State private var editing: TableRow?
    @State private var adding = false
    @State private var schema = false
    @State private var versions = false
    @State private var removing: TableRow?
    @State private var file: SharedFile?

    private var table: SandyTable? { store.table(tableID) }

    private var shown: [TableRow] {
        let q = search.trimmingCharacters(in: .whitespaces)
        var rows = q.isEmpty ? store.rows : store.rows.filter { r in
            r.values.values.contains { TablesStore.plain($0).localizedCaseInsensitiveContains(q) }
        }
        if let field = sortField {
            rows.sort { a, b in
                let x = a.values[field], y = b.values[field]
                let less: Bool
                if let n = x?.number, let m = y?.number { less = n < m }
                else { less = (x.map(TablesStore.plain) ?? "") < (y.map(TablesStore.plain) ?? "") }
                return sortDown ? !less : less
            }
        }
        return rows
    }

    var body: some View {
        List {
            if !store.notice.isEmpty {
                Text(store.notice).font(Theme.Typography.callout).foregroundColor(Theme.Colors.secondaryText)
            }
            if let table {
                if shown.isEmpty && !store.loading {
                    LivelyEmptyState(line: lang.s("tables.emptyRows"))
                }
                ForEach(shown) { row in
                    Button { editing = row } label: { TableRowLine(table: table, row: row) }
                        .buttonStyle(.plain)
                        .swipeActions(edge: .trailing) {
                            Button(role: .destructive) { removing = row } label: {
                                Label(lang.s("common.delete"), systemImage: "trash")
                            }
                        }
                }
                if store.hasMore {
                    ProgressView().frame(maxWidth: .infinity)
                        .task { await store.more(api: state.api) }
                }
            }
        }
        .listStyle(.plain)
        .searchable(text: $search, prompt: lang.s("tables.search"))
        .navigationTitle(table?.name ?? "")
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus.circle.fill") }
                    .accessibilityLabel(lang.s("tables.addRow"))
            }
            ToolbarItem(placement: .navigationBarLeading) { menu }
        }
        .task { await store.open(tableID, api: state.api) }
        .refreshable { await store.open(tableID, api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyTablesChanged)) { _ in
            Task { await store.open(tableID, api: state.api) }
        }
        .sheet(item: $editing) { row in
            if let table { TableRowSheet(store: store, table: table, row: row).environmentObject(lang) }
        }
        .sheet(isPresented: $adding) {
            if let table { TableRowSheet(store: store, table: table, row: nil).environmentObject(lang) }
        }
        .sheet(isPresented: $schema) {
            if let table { TableSchemaSheet(store: store, table: table).environmentObject(lang) }
        }
        .sheet(isPresented: $versions) {
            TableVersionsSheet(store: store, tableID: tableID).environmentObject(lang)
        }
        .sheet(item: $file) { ShareSheet(items: [$0.url]) }
        .confirmationDialog(lang.s("tables.deleteRowAsk"), isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible) {
            Button(lang.s("common.delete"), role: .destructive) {
                if let row = removing { Task { await store.delete(table: tableID, row: row, api: state.api) } }
            }
        }
    }

    private var menu: some View {
        Menu {
            Menu(lang.s("tables.sort")) {
                ForEach(table?.fields ?? []) { f in
                    Button {
                        if sortField == f.id { sortDown.toggle() } else { sortField = f.id; sortDown = false }
                    } label: {
                        if sortField == f.id {
                            Label(f.name, systemImage: sortDown ? "arrow.down" : "arrow.up")
                        } else {
                            Text(f.name)
                        }
                    }
                }
            }
            Button { schema = true } label: { Label(lang.s("tables.fields"), systemImage: "list.bullet.rectangle") }
            Button { Task { await export() } } label: {
                Label(lang.s("tables.export"), systemImage: "square.and.arrow.up")
            }
            Button { versions = true } label: {
                Label(lang.s("tables.versions"), systemImage: "clock.arrow.circlepath")
            }
        } label: {
            Image(systemName: "ellipsis.circle")
        }
        .accessibilityLabel(lang.s("tables.more"))
    }

    private func export() async {
        guard let table else { return }
        do {
            let data = try await state.api.exportTable(id: tableID)
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(tableID, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let url = folder.appendingPathComponent(table.name.replacingOccurrences(of: "/", with: "-") + ".csv")
            try data.write(to: url, options: .atomic)
            file = SharedFile(url: url)
        } catch {
            store.notify("tables.exportFailed")
        }
    }
}

/// A row: its naming field large, the others small beside their names; a rating as stars,
/// a choice as a badge.
private struct TableRowLine: View {
    let table: SandyTable
    let row: TableRow

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(row.text.isEmpty ? "—" : row.text)
                .font(Theme.Typography.body.weight(.semibold))
                .foregroundColor(Theme.Colors.primaryText)
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(table.fields.filter { $0.id != table.keyField }) { f in
                    if let value = row.values[f.id], value != .null {
                        cell(f, value)
                    }
                }
            }
        }
        .padding(.vertical, Theme.Spacing.xs)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func cell(_ f: TableField, _ value: JSONValue) -> some View {
        switch f.type {
        case "rating":
            Text(String(repeating: "★", count: Int(value.number ?? 0)))
                .font(Theme.Typography.caption).foregroundColor(Theme.Colors.accent)
                .accessibilityLabel("\(f.name) \(TablesStore.plain(value))")
        case "choice":
            Text(TablesStore.plain(value))
                .font(Theme.Typography.caption)
                .padding(.horizontal, Theme.Spacing.sm).padding(.vertical, 2)
                .background(Capsule().fill(Theme.Colors.surface))
        default:
            Text("\(f.name): \(TablesStore.plain(value))\(f.unit.map { " \($0)" } ?? "")")
                .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                .lineLimit(1)
        }
    }
}

/// The versions of its fields kept, and a step back (asked first).
private struct TableVersionsSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: TablesStore
    let tableID: String
    @State private var kept: [TableVersion] = []
    @State private var asking = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button(lang.s("tables.restore")) { asking = true }
                } footer: { Text(lang.s("tables.restoreHint")) }
                Section(lang.s("tables.versions")) {
                    if kept.isEmpty { Text(lang.s("tables.noVersions")).foregroundColor(Theme.Colors.secondaryText) }
                    ForEach(kept) { v in
                        VStack(alignment: .leading) {
                            Text(String(format: lang.s("tables.version"), AppLocale.number(v.version)))
                                .font(Theme.Typography.callout.weight(.semibold))
                            Text((v.fields ?? []).map(\.name).joined(separator: lang.s("common.listSeparator")))
                                .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                        }
                    }
                }
            }
            .navigationTitle(lang.s("tables.versions"))
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(lang.s("common.done")) { dismiss() } } }
            .task { kept = (try? await state.api.tableVersions(id: tableID)) ?? [] }
            .confirmationDialog(lang.s("tables.restoreAsk"), isPresented: $asking, titleVisibility: .visible) {
                Button(lang.s("tables.restore")) {
                    Task {
                        await store.restore(tableID, api: state.api)
                        dismiss()
                    }
                }
            }
        }
    }
}
