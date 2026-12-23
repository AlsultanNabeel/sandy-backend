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
struct TableGrid: View {
    @EnvironmentObject var lang: LanguageManager
    let table: SandyTable
    let rows: [TableRow]
    let sortField: String?
    let sortDown: Bool
    let hasMore: Bool
    let sort: (String) -> Void
    let open: (TableRow) -> Void
    /// nil on a page's table: a row is changed there only by its button.
    var remove: ((TableRow) -> Void)?
    var moreFailed = false
    var more: () async -> Void = {}
    @ScaledMetric(relativeTo: .body) private var rowHeight: CGFloat = 44
    @ScaledMetric(relativeTo: .body) private var scale: CGFloat = 1

    private var first: TableField? { TablesStore.pinned(in: table) }
    private var rest: [TableField] { table.fields.filter { $0.id != first?.id } }
    private var numberWidth: CGFloat { 44 * scale }

    private func width(_ f: TableField) -> CGFloat {
        let base: CGFloat
        switch f.type {
        case "number": base = 110
        case "date": base = 120
        case "choice": base = 120
        case "rating": base = 100
        default: base = f.id == first?.id ? 150 : 170
        }
        return base * scale
    }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            fixed
            Rectangle().fill(Theme.Colors.hairline).frame(width: 1)
            ScrollView(.horizontal) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 0) { ForEach(rest) { header($0) } }
                    ForEach(Array(rows.enumerated()), id: \.element.id) { i, row in
                        HStack(spacing: 0) {
                            ForEach(rest) { f in
                                TableCell(field: f, value: row.values[f.id])
                                    .font(Theme.Typography.callout)
                                    .frame(width: width(f), height: rowHeight,
                                           alignment: f.type == "number" ? .trailing : .leading)
                            }
                        }
                        .background(stripe(i))
                        .contentShape(Rectangle())
                        .onTapGesture { open(row) }
                        .contextMenu { delete(row) }
                    }
                    if hasMore { Color.clear.frame(height: rowHeight) }
                }
                .accessibilityHidden(true)
            }
        }
    }

    /// The column that stays put: the pinned field's cells, else each row's number.
    private var fixed: some View {
        LazyVStack(spacing: 0) {
            if let first {
                header(first)
            } else {
                Text(verbatim: "#")
                    .font(Theme.Typography.caption.weight(.semibold))
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(width: numberWidth, height: rowHeight)
                    .background(Theme.Colors.surface)
                    .accessibilityLabel(lang.s("tables.rowNumber"))
            }
            ForEach(Array(rows.enumerated()), id: \.element.id) { i, row in
                Button { open(row) } label: {
                    Group {
                        if let first {
                            TableCell(field: first, value: row.values[first.id])
                                .font(Theme.Typography.callout.weight(.semibold))
                                .frame(width: width(first), height: rowHeight, alignment: .leading)
                        } else {
                            Text(verbatim: AppLocale.number(i + 1))
                                .font(Theme.Typography.caption).monospacedDigit()
                                .foregroundColor(Theme.Colors.secondaryText)
                                .frame(width: numberWidth, height: rowHeight)
                        }
                    }
                    .background(stripe(i))
                }
                .buttonStyle(.plain)
                .contextMenu { delete(row) }
                .accessibilityLabel(spoken(row))
            }
            if hasMore {
                MoreRows(failed: moreFailed, have: rows.count, more: more).frame(height: rowHeight)
            }
        }
        .frame(width: first.map { width($0) } ?? numberWidth)
    }

    private func header(_ f: TableField) -> some View {
        Button { sort(f.id) } label: {
            HStack(spacing: 4) {
                Text(f.name).lineLimit(1)
                if sortField == f.id {
                    Image(systemName: sortDown ? "chevron.down" : "chevron.up").font(.caption2.weight(.bold))
                }
            }
            .font(Theme.Typography.caption.weight(.semibold))
            .foregroundColor(sortField == f.id ? Theme.Colors.accent : Theme.Colors.secondaryText)
            .padding(.horizontal, Theme.Spacing.sm)
            .frame(width: width(f), height: rowHeight, alignment: f.type == "number" ? .trailing : .leading)
            .background(Theme.Colors.surface)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(f.name)
        .accessibilityValue(sortField == f.id ? lang.s(sortDown ? "tables.sortedDown" : "tables.sortedUp") : "")
        .accessibilityHint(lang.s("tables.sortHint"))
    }

    private func stripe(_ i: Int) -> Color {
        i.isMultiple(of: 2) ? Color.clear : Theme.Colors.surface.opacity(0.45)
    }

    @ViewBuilder
    private func delete(_ row: TableRow) -> some View {
        if let remove {
            Button(role: .destructive) { remove(row) } label: {
                Label(lang.s("common.delete"), systemImage: "trash")
            }
        }
    }

    /// The whole row for VoiceOver: its title, then each other filled field with its name.
    private func spoken(_ row: TableRow) -> String {
        let title = TablesStore.title(row, in: table)
        let others = table.fields.compactMap { f -> String? in
            guard f.id != title.field, let v = row.values[f.id] else { return nil }
            let s = TablesStore.shown(v, field: f)
            return s.isEmpty ? nil : "\(f.name) \(s)"
        }
        return ([title.text] + others).joined(separator: lang.s("common.listSeparator"))
    }
}

/// The end of the rows read so far: reads the next page as it shows, or offers it again when
/// it did not come.
private struct MoreRows: View {
    @EnvironmentObject var lang: LanguageManager
    let failed: Bool
    let have: Int
    let more: () async -> Void

    var body: some View {
        if failed {
            Button { Task { await more() } } label: {
                Image(systemName: "arrow.clockwise")
                    .foregroundColor(Theme.Colors.accent)
                    .frame(minWidth: 44, minHeight: 44)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(lang.s("common.retry"))
        } else {
            // Still on screen after a page (a short one, or a search): the next one is read too.
            ProgressView().task(id: have) { await more() }
        }
    }
}

/// One cell by its field's type: a number with its unit in even digits, a date in the app's
/// language, a choice as a badge, a rating as stars, a yes as a check, text on one line. Only
/// its own value: an empty cell stays empty (9 Dec 2026: the date showed twice in a row).
private struct TableCell: View {
    let field: TableField
    let value: JSONValue?

    var body: some View {
        Group {
            if let value, value != .null {
                switch (field.type, value) {
                case (_, .bool(let yes)):
                    Image(systemName: yes ? "checkmark" : "minus")
                        .foregroundColor(yes ? Theme.Colors.success : Theme.Colors.tertiaryText)
                case ("choice", _):
                    Text(TablesStore.plain(value))
                        .font(Theme.Typography.caption)
                        .padding(.horizontal, Theme.Spacing.sm).padding(.vertical, 2)
                        .background(Capsule().fill(Theme.Colors.surface))
                case ("rating", _):
                    Text(TablesStore.shown(value, field: field)).foregroundColor(Theme.Colors.accent)
                case ("number", _):
                    Text(TablesStore.shown(value, field: field)).monospacedDigit()
                        .foregroundColor(Theme.Colors.primaryText)
                default:
                    Text(TablesStore.shown(value, field: field)).foregroundColor(Theme.Colors.primaryText)
                }
            }
        }
        .lineLimit(1)
        .truncationMode(.tail)
        .padding(.horizontal, Theme.Spacing.sm)
    }
}

/// A row as a card: its title large (the naming field, or the next filled one), the others
/// small beside their names; a rating as stars, a choice as a badge.
private struct TableRowLine: View {
    let table: SandyTable
    let row: TableRow

    var body: some View {
        let title = TablesStore.title(row, in: table)
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(title.text)
                .font(Theme.Typography.body.weight(.semibold))
                .foregroundColor(Theme.Colors.primaryText)
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(table.fields.filter { $0.id != table.keyField && $0.id != title.field }) { f in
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
            Text(TablesStore.shown(value, field: f))
                .font(Theme.Typography.caption).foregroundColor(Theme.Colors.accent)
                .accessibilityLabel("\(f.name) \(TablesStore.plain(value))")
        case "choice":
            Text(TablesStore.plain(value))
                .font(Theme.Typography.caption)
                .padding(.horizontal, Theme.Spacing.sm).padding(.vertical, 2)
                .background(Capsule().fill(Theme.Colors.surface))
        default:
            Text("\(f.name): \(TablesStore.shown(value, field: f))")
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
