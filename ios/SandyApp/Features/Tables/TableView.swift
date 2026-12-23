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
                              detail: lang.n("tables.rows", t.rows))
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

struct TableCard: View {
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
        .cardSurface(cornerRadius: Theme.Radius.card)
        .accessibilityElement(children: .combine)
    }
}

/// One table: its rows in columns, the row's number (or the field he pinned) fixed while the
/// rest scroll sideways, a column's header sorts by it (again: the other way), a search; or, his
/// choice, a card a row. Its row sheet, fields, file and versions.
struct TableView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: TablesStore
    let tableID: String
    @Environment(\.dismiss) private var dismiss
    @AppStorage("tables.asCards") private var asCards = false
    @State private var search = ""
    @State private var sortField: String?
    @State private var sortDown = false
    @State private var editing: TableRow?
    @State private var adding = false
    @State private var schema = false
    @State private var versions = false
    @State private var file: SharedFile?

    private var table: SandyTable? { store.table(tableID) }

    private var shown: [TableRow] {
        let q = search.trimmingCharacters(in: .whitespaces)
        let rows = q.isEmpty ? store.rows : store.rows.filter { r in
            r.values.values.contains { TablesStore.plain($0).localizedCaseInsensitiveContains(q) }
        }
        guard let id = sortField, let field = table?.fields.first(where: { $0.id == id }) else { return rows }
        return TablesStore.sorted(rows, by: field, down: sortDown)
    }

    private var wantsAll: Bool {
        store.hasMore && !store.moreFailed
            && (sortField != nil || !search.trimmingCharacters(in: .whitespaces).isEmpty)
    }

    private func sort(by id: String) {
        if sortField == id { sortDown.toggle() } else { sortField = id; sortDown = false }
    }

    var body: some View {
        Group {
            if asCards { cards } else { grid }
        }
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
        // A search or a sort looks in every row, so the pages left are read.
        .task(id: wantsAll) { if wantsAll { await store.all(api: state.api) } }
        // Deleted from its fields sheet: the table's screen goes too («تراجع» brings it back).
        .onChange(of: store.tables.map(\.id)) { old, new in
            if old.contains(tableID) && !new.contains(tableID) { dismiss() }
        }
        .pullToRefresh { await store.open(tableID, api: state.api) }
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
    }

    /// Gone at once, with «تراجع» on the bar: the row comes back whole.
    private func remove(_ row: TableRow) {
        guard let table else { return }
        store.delete(table: tableID, row: row, label: TablesStore.title(row, in: table).text, api: state.api)
    }

    @ViewBuilder
    private var notice: some View {
        if !store.notice.isEmpty {
            Text(store.notice).font(Theme.Typography.callout).foregroundColor(Theme.Colors.secondaryText)
        }
    }

    @ViewBuilder
    private var empty: some View {
        if shown.isEmpty && !store.loading && !store.hasMore {
            LivelyEmptyState(line: lang.s("tables.emptyRows"))
        }
    }

    private var grid: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                notice.padding(.horizontal)
                if let table {
                    TableGrid(table: table, rows: shown, sortField: sortField, sortDown: sortDown,
                              hasMore: store.hasMore, sort: sort(by:), open: { editing = $0 },
                              remove: remove, moreFailed: store.moreFailed,
                              more: { await store.more(api: state.api) })
                    empty
                }
            }
        }
    }

    private var cards: some View {
        List {
            notice
            if let table {
                empty
                ForEach(shown) { row in
                    Button { editing = row } label: { TableRowLine(table: table, row: row) }
                        .buttonStyle(.plain)
                        .swipeActions(edge: .trailing) {
                            Button(role: .destructive) { remove(row) } label: {
                                Label(lang.s("common.delete"), systemImage: "trash")
                            }
                        }
                }
                if store.hasMore {
                    MoreRows(failed: store.moreFailed, have: store.rows.count) { await store.more(api: state.api) }
                        .frame(maxWidth: .infinity)
                }
            }
        }
        .listStyle(.plain)
    }

    private var menu: some View {
        Menu {
            Button { asCards.toggle() } label: {
                if asCards {
                    Label(lang.s("tables.asTable"), systemImage: "tablecells")
                } else {
                    Label(lang.s("tables.asCards"), systemImage: "rectangle.grid.1x2")
                }
            }
            Menu(lang.s("tables.sort")) {
                ForEach(table?.fields ?? []) { f in
                    Button { sort(by: f.id) } label: {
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

/// The rows in columns: a small column of row numbers (1, 2, 3…) stays put at the leading side
/// (the right in Arabic) while every field scrolls sideways beside it; the field the server
/// pinned (`SandyTable.pinned`: his word, or a plain name or title) takes that place instead. A tap
/// on a header sorts by that column, a tap on a row opens it, a long press offers its delete.
/// Every row has one height, so the two halves stay in line, and a cell shows only its own value.
/// VoiceOver reads a row whole from its first cell. A page's table piece draws its rows with it
/// too (`BoardTablePiece`).

/// The versions of its fields kept, and a step back (asked first).
private struct TableVersionsSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: TablesStore
    let tableID: String
    @State private var kept: [TableVersion] = []
    @State private var failed = false
    @State private var asking = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button(lang.s("tables.restore")) { asking = true }
                } footer: { Text(lang.s("tables.restoreHint")) }
                Section(lang.s("tables.versions")) {
                    if kept.isEmpty {
                        Text(lang.s(failed ? "boards.versionsFailed" : "tables.noVersions"))
                            .foregroundColor(Theme.Colors.secondaryText)
                    }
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
            .task {
                do {
                    kept = try await state.api.tableVersions(id: tableID)
                    failed = false
                } catch {
                    failed = !error.isCancellation
                }
            }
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
