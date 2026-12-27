import Charts
import SwiftUI

/// One piece of a page, by its type. A piece the server could not fill shows its sentence on a
/// grey card; a type this app does not know shows «update the app»; the rest of the page is drawn
/// either way. Every word comes from his data or the server, drawn as written (`Text(verbatim:)`:
/// no Markdown, no link that was not a plain web address on an item).
struct PieceView: View {
    @EnvironmentObject var lang: LanguageManager
    let piece: BoardPiece
    /// Off offline and on an old version: a press cannot wait to be sent later.
    var canPress = true
    var pressing = false
    /// A press of this piece's button, on one of its rows when it has a row button.
    var press: (String?) -> Void = { _ in }

    var body: some View {
        if let error = piece.error {
            card { PieceTitle(piece.title); Text(verbatim: error.message).foregroundColor(Theme.Colors.secondaryText) }
                .opacity(0.8)
        } else {
            switch piece.type {
            case .heading: HeadingPiece(piece: piece)
            case .text: card { TextPiece(piece: piece) }
            case .stat: card { StatPiece(piece: piece) }
            case .table: card { BoardTablePiece(piece: piece, canPress: canPress && !pressing, press: press) }
            case .list: card { ListPiece(piece: piece) }
            case .chart: card { ChartPiece(piece: piece) }
            case .rating: card { RatingPiece(piece: piece) }
            case .button: ButtonPiece(piece: piece, canPress: canPress, pressing: pressing) { press(nil) }
            case .unknown:
                card { Text(verbatim: lang.s("boards.updatePiece")).foregroundColor(Theme.Colors.secondaryText) }
            }
        }
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) { content() }
            .font(Theme.Typography.body)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Theme.Spacing.md)
            .cardSurface(cornerRadius: Theme.Radius.card)
    }
}

private struct PieceTitle: View {
    let text: String?
    var tone: String?

    init(_ text: String?, tone: String? = nil) {
        self.text = text
        self.tone = tone
    }

    var body: some View {
        if let text, !text.isEmpty {
            Text(verbatim: text)
                .font(Theme.Typography.callout.weight(.semibold))
                .foregroundColor(tone == "warning" ? Theme.Colors.warn : Theme.Colors.secondaryText)
                .accessibilityAddTraits(.isHeader)
        }
    }
}

private struct HeadingPiece: View {
    let piece: BoardPiece

    var body: some View {
        Text(verbatim: piece.text ?? "")
            .font(piece.level == 2 ? Theme.Typography.headline : Theme.Typography.title)
            .foregroundColor(Theme.Colors.primaryText)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, Theme.Spacing.sm)
            .accessibilityAddTraits(.isHeader)
    }
}

/// His words, or the last result of a task of his.
private struct TextPiece: View {
    let piece: BoardPiece

    var body: some View {
        PieceTitle(piece.title)
        Text(verbatim: piece.data?.text ?? piece.text ?? "")
            .foregroundColor(Theme.Colors.primaryText)
            .fixedSize(horizontal: false, vertical: true)
        if let at = BoardTime.shown(piece.data?.at) {
            Text(verbatim: at).font(Theme.Typography.caption).foregroundColor(Theme.Colors.tertiaryText)
        }
    }
}

private struct StatPiece: View {
    let piece: BoardPiece

    var body: some View {
        let data = piece.data
        PieceTitle(piece.title)
        Text(verbatim: BoardsStore.number(data?.value, unit: data?.unit ?? piece.unit))
            .font(Theme.Typography.largeTitle)
            .monospacedDigit()
            .foregroundColor(data?.alert == true ? Theme.Colors.warn : Theme.Colors.primaryText)
    }
}

/// His table's rows in columns, as the Tables screen draws them (`TableGrid`). A row with a
/// button: a tap on it offers the button for that row.
private struct BoardTablePiece: View {
    @EnvironmentObject var lang: LanguageManager
    @EnvironmentObject var state: AppState
    let piece: BoardPiece
    let canPress: Bool
    let press: (String?) -> Void
    @State private var sortField: String?
    @State private var sortDown = false
    @State private var chosen: TableRow?

    private var table: SandyTable {
        let columns = piece.data?.columns ?? []
        return SandyTable(id: piece.id, name: piece.title ?? "", fields: columns, keyField: columns.first?.id,
                          rows: piece.data?.count ?? 0, rev: 0, version: 0, pinned: piece.data?.pinned)
    }

    private var rows: [TableRow] {
        let rows = piece.data?.rows ?? []
        guard let id = sortField, let field = table.fields.first(where: { $0.id == id }) else { return rows }
        return TablesStore.sorted(rows, by: field, down: sortDown)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) { content }
            .confirmationDialog(chosen.map { TablesStore.title($0, in: table).text } ?? "",
                                isPresented: Binding(get: { chosen != nil }, set: { if !$0 { chosen = nil } }),
                                titleVisibility: .visible) {
                if let row = chosen, let button = piece.rowButton {
                    Button(button.label) { press(row.id) }
                }
            }
    }

    @ViewBuilder
    private var content: some View {
        PieceTitle(piece.title)
        if rows.isEmpty {
            Text(verbatim: piece.empty ?? lang.s("boards.emptyList")).foregroundColor(Theme.Colors.secondaryText)
        } else {
            TableGrid(table: table, rows: rows, sortField: sortField, sortDown: sortDown, hasMore: false,
                      sort: { id in
                          if sortField == id { sortDown.toggle() } else { sortField = id; sortDown = false }
                      },
                      open: { row in if piece.rowButton != nil && canPress && buttonOn { chosen = row } })
                .padding(.horizontal, -Theme.Spacing.md)
        }
        if let why = piece.data?.button?.why, piece.rowButton != nil {
            Text(verbatim: why).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
        }
        if let more = piece.data?.more, more > 0, state.showsTables, let name = piece.source?.table {
            NavigationLink { BoardTableOpen(name: name) } label: {
                Text(verbatim: String(format: lang.s("boards.moreRows"), AppLocale.number(more)))
                    .font(Theme.Typography.caption.weight(.semibold))
            }
            .accessibilityHint(lang.s("boards.openTable"))
        }
    }

    private var buttonOn: Bool { piece.data?.button?.enabled ?? false }
}

/// «كمان N»: the whole table on the Tables screen, found by its name.
private struct BoardTableOpen: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = TablesStore()
    @State private var asked = false
    let name: String

    var body: some View {
        Group {
            if let t = store.tables.first(where: { $0.name == name }) {
                TableView(store: store, tableID: t.id)
            } else if store.loading || !asked {
                ProgressView()
            } else {
                // The table was renamed or dropped, or the list did not come.
                SandyNotice(store.notice.isEmpty ? lang.s("boards.tableGone") : store.notice,
                            kind: .gentleWarning).padding()
            }
        }
        .task {
            await store.load(api: state.api)
            asked = true
        }
    }
}

private struct ListPiece: View {
    @EnvironmentObject var lang: LanguageManager
    let piece: BoardPiece

    var body: some View {
        let items = piece.data?.items ?? []
        PieceTitle(piece.title, tone: piece.tone)
        if items.isEmpty {
            Text(verbatim: piece.empty ?? lang.s("boards.emptyList")).foregroundColor(Theme.Colors.secondaryText)
        }
        ForEach(Array(items.enumerated()), id: \.offset) { _, item in
            VStack(alignment: .leading, spacing: 2) {
                if let url = BoardTime.web(item.url) {
                    Link(destination: url) { Text(verbatim: item.title).multilineTextAlignment(.leading) }
                } else {
                    Text(verbatim: item.title).foregroundColor(Theme.Colors.primaryText)
                }
                let under = [item.detail.map { BoardsStore.axisLabel($0, type: "date") }, BoardTime.shown(item.at)]
                    .compactMap { $0 }.filter { !$0.isEmpty }
                if !under.isEmpty {
                    Text(verbatim: under.joined(separator: " · "))
                        .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                }
            }
            .accessibilityElement(children: .combine)
        }
        if let more = piece.data?.more, more > 0 {
            Text(verbatim: String(format: lang.s("boards.moreRows"), AppLocale.number(more)))
                .font(Theme.Typography.caption).foregroundColor(Theme.Colors.tertiaryText)
        }
    }
}

/// A line or bars over his values, the axes named by his fields; in Arabic the x axis runs from
/// the right, as he reads.
private struct ChartPiece: View {
    @EnvironmentObject var lang: LanguageManager
    let piece: BoardPiece

    var body: some View {
        let data = piece.data
        let points = data?.points ?? []
        let xName = data?.x?.name ?? ""
        let yName = data?.y?.name ?? ""
        let labels = points.map { BoardsStore.axisLabel($0.x, type: data?.x?.type) }
        let order = labels.reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        PieceTitle(piece.title)
        if points.isEmpty {
            Text(verbatim: piece.empty ?? lang.s("boards.emptyList")).foregroundColor(Theme.Colors.secondaryText)
        } else {
            Chart(Array(zip(labels, points).enumerated()), id: \.offset) { _, pair in
                if (data?.style ?? piece.style) == "line" {
                    LineMark(x: .value(xName, pair.0), y: .value(yName, pair.1.y))
                        .foregroundStyle(Theme.Colors.accent)
                    PointMark(x: .value(xName, pair.0), y: .value(yName, pair.1.y))
                        .foregroundStyle(Theme.Colors.accent)
                } else {
                    BarMark(x: .value(xName, pair.0), y: .value(yName, pair.1.y))
                        .foregroundStyle(Theme.Colors.accent.gradient)
                }
            }
            .chartXScale(domain: lang.lang.layoutDirection == .rightToLeft ? order.reversed() : order)
            .chartYAxis { NumberAxis() }
            .chartXAxisLabel(xName)
            .chartYAxisLabel(data?.y?.unit.map { "\(yName) (\($0))" } ?? yName)
            .frame(height: 180)
            .accessibilityLabel(piece.title ?? yName)
            .accessibilityValue(zip(labels, points).map { "\($0.0) \(BoardsStore.number($0.1.y, unit: data?.y?.unit))" }
                .joined(separator: lang.s("common.listSeparator")))
        }
    }
}

private struct RatingPiece: View {
    @EnvironmentObject var lang: LanguageManager
    let piece: BoardPiece

    var body: some View {
        let data = piece.data
        let most = max(1, data?.max ?? 5)
        let value = data?.value ?? 0
        PieceTitle(piece.title)
        HStack(spacing: 2) {
            ForEach(0..<most, id: \.self) { i in
                Image(systemName: value >= Double(i) + 0.75 ? "star.fill"
                      : value >= Double(i) + 0.25 ? "star.leadinghalf.filled" : "star")
            }
        }
        .foregroundColor(Theme.Colors.accent)
        .accessibilityHidden(true)
        Text(verbatim: String(format: lang.s("boards.ratingOf"), BoardsStore.number(data?.value, unit: nil),
                              AppLocale.number(most))
             + (data?.count.map { " · " + lang.n("boards.ratings", $0) } ?? ""))
            .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
    }
}

private struct ButtonPiece: View {
    let piece: BoardPiece
    let canPress: Bool
    let pressing: Bool
    let press: () -> Void

    private var enabled: Bool { (piece.data?.enabled ?? false) && canPress && !pressing }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Group {
                if piece.style == "prominent" {
                    Button(action: press) { label }.buttonStyle(.borderedProminent)
                } else {
                    Button(action: press) { label }.buttonStyle(.bordered)
                }
            }
            .disabled(!enabled)
            if let why = piece.data?.why {
                Text(verbatim: why).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
            }
        }
    }

    private var label: some View {
        HStack {
            if pressing { ProgressView() }
            Text(verbatim: piece.label ?? "")
        }
        .font(Theme.Typography.button)
        .frame(maxWidth: .infinity)
    }
}

/// A time the server sent, as the app shows it; and a web address an item may open.
enum BoardTime {
    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()
    private static let isoPlain = ISO8601DateFormatter()

    static func shown(_ raw: String?) -> String? {
        guard let raw, let at = iso.date(from: raw) ?? isoPlain.date(from: raw) else { return nil }
        return AppLocale.dateTime(at, dateStyle: .medium, timeStyle: .short)
    }

    /// Only a plain web address opens: never a link into the app from a page's words.
    static func web(_ raw: String?) -> URL? {
        guard let raw, let url = URL(string: raw), ["http", "https"].contains(url.scheme?.lowercased() ?? "") else {
            return nil
        }
        return url
    }
}
