import SwiftUI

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
    @ScaledMetric(relativeTo: .body) private var rowHeight: CGFloat = 48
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
            ScrollView(.horizontal) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 0) { ForEach(rest) { header($0) } }
                    ForEach(rows) { row in
                        HStack(spacing: 0) {
                            ForEach(rest) { f in
                                TableCell(field: f, value: row.values[f.id])
                                    .font(Theme.Typography.label)
                                    .frame(width: width(f), height: rowHeight,
                                           alignment: f.type == "number" ? .trailing : .leading)
                            }
                        }
                        .background(line)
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
                    .font(Theme.Typography.label)
                    .foregroundColor(Theme.Colors.quiet)
                    .frame(width: numberWidth, height: rowHeight)
                    .accessibilityLabel(lang.s("tables.rowNumber"))
            }
            ForEach(Array(rows.enumerated()), id: \.element.id) { i, row in
                Button { open(row) } label: {
                    Group {
                        if let first {
                            TableCell(field: first, value: row.values[first.id])
                                .font(Theme.Typography.strong)
                                .frame(width: width(first), height: rowHeight, alignment: .leading)
                        } else {
                            Text(verbatim: AppLocale.number(i + 1))
                                .font(Theme.Typography.quiet).monospacedDigit()
                                .foregroundColor(Theme.Colors.quiet)
                                .frame(width: numberWidth, height: rowHeight)
                        }
                    }
                    .background(line)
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
                    Image(systemName: sortDown ? "chevron.down" : "chevron.up").symbol(11, weight: .bold)
                }
            }
            .font(Theme.Typography.label)
            .foregroundColor(sortField == f.id ? Theme.Colors.ice : Theme.Colors.quiet)
            .padding(.horizontal, Theme.Spacing.sm)
            .frame(width: width(f), height: rowHeight, alignment: f.type == "number" ? .trailing : .leading)
            }
        .buttonStyle(.plain)
        .accessibilityLabel(f.name)
        .accessibilityValue(sortField == f.id ? lang.s(sortDown ? "tables.sortedDown" : "tables.sortedUp") : "")
        .accessibilityHint(lang.s("tables.sortHint"))
    }

    /// The line over a row.
    private var line: some View {
        Rectangle().fill(Theme.Colors.line).frame(height: 1).frame(maxHeight: .infinity, alignment: .top)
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
struct MoreRows: View {
    @EnvironmentObject var lang: LanguageManager
    let failed: Bool
    let have: Int
    let more: () async -> Void

    var body: some View {
        if failed {
            Button { Task { await more() } } label: {
                Image(systemName: "arrow.clockwise")
                    .foregroundColor(Theme.Colors.ice)
                    .frame(minWidth: 44, minHeight: 44)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(lang.s("common.retry"))
        } else {
            // Still on screen after a page (a short one, or a search): the next one is read too.
            LoadingDots().task(id: have) { await more() }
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
                        .foregroundColor(yes ? Theme.Colors.ice : Theme.Colors.quiet)
                case ("choice", _):
                    Text(TablesStore.plain(value))
                        .font(Theme.Typography.quiet)
                        .padding(.horizontal, Theme.Spacing.sm).padding(.vertical, 2)
                        .background(Capsule().fill(Theme.Colors.surface2))
                case ("rating", _):
                    Text(TablesStore.shown(value, field: field)).foregroundColor(Theme.Colors.ice)
                case ("number", _):
                    Text(TablesStore.shown(value, field: field)).monospacedDigit()
                        .foregroundColor(Theme.Colors.text)
                default:
                    Text(TablesStore.shown(value, field: field)).foregroundColor(Theme.Colors.text)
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
struct TableRowLine: View {
    let table: SandyTable
    let row: TableRow

    var body: some View {
        let title = TablesStore.title(row, in: table)
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(title.text)
                .font(Theme.Typography.strong)
                .foregroundColor(Theme.Colors.text)
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(table.fields.filter { $0.id != table.keyField && $0.id != title.field }) { f in
                    if let value = row.values[f.id], value != .null {
                        cell(f, value)
                    }
                }
            }
        }
        .padding(.vertical, Theme.Spacing.sm)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func cell(_ f: TableField, _ value: JSONValue) -> some View {
        switch f.type {
        case "rating":
            Text(TablesStore.shown(value, field: f))
                .font(Theme.Typography.quiet).foregroundColor(Theme.Colors.ice)
                .accessibilityLabel("\(f.name) \(TablesStore.plain(value))")
        case "choice":
            Text(TablesStore.plain(value))
                .font(Theme.Typography.quiet)
                .padding(.horizontal, Theme.Spacing.sm).padding(.vertical, 2)
                .background(Capsule().fill(Theme.Colors.surface2))
        default:
            Text("\(f.name): \(TablesStore.shown(value, field: f))")
                .font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet)
                .lineLimit(1)
        }
    }
}
