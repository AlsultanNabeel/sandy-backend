import SwiftUI

/// A comparison as a comparison (`compare` part): the items as columns, a line per criterion with its
/// name over the values and the best one bright, and the sources to open. With a very large text the
/// values of a criterion stand under each other instead. VoiceOver reads it line by line.
struct CompareCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.openURL) private var openURL
    @Environment(\.dynamicTypeSize) private var typeSize
    let compare: ChatCompare
    /// Off when the words over it already say it.
    var showsSummary = true

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
            if showsSummary, let summary = compare.summary { QuietNote(summary) }
            VStack(spacing: Theme.Spacing.md) {
                if !typeSize.isAccessibilitySize {
                    columns { index in
                        Text(verbatim: compare.items[index])
                            .font(Theme.Typography.strong)
                            .foregroundColor(Theme.Colors.eye)
                    }
                    .accessibilityElement(children: .combine)
                }
                ForEach(Array(compare.rows.enumerated()), id: \.offset) { _, row in line(row) }
            }
            if !compare.sources.isEmpty { sources }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(format: lang.s("chat.part.compare"), compare.title))
    }

    private func columns<Cell: View>(@ViewBuilder _ cell: @escaping (Int) -> Cell) -> some View {
        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            ForEach(compare.items.indices, id: \.self) { index in
                cell(index)
                    .multilineTextAlignment(.center)
                    .lineLimit(3)
                    .minimumScaleFactor(0.7)
                    .frame(maxWidth: .infinity)
            }
        }
    }

    private func line(_ row: ChatCompare.Row) -> some View {
        VStack(spacing: Theme.Spacing.xs) {
            Text(verbatim: row.label)
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.quiet)
            if typeSize.isAccessibilitySize {
                ForEach(compare.items.indices, id: \.self) { index in
                    value(row, index, named: compare.items[index] + ": ")
                }
            } else {
                columns { value(row, $0) }
            }
            Rectangle().fill(Theme.Colors.line).frame(height: 1).padding(.top, Theme.Spacing.sm)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken(row))
    }

    private func value(_ row: ChatCompare.Row, _ index: Int, named: String = "") -> some View {
        let best = row.best == index
        let value = row.values.indices.contains(index) ? row.values[index] : ""
        return Text(verbatim: named + (value.isEmpty ? "–" : value))
            .font(best ? Theme.Typography.strong : Theme.Typography.body)
            .foregroundColor(best ? Theme.Colors.eye : Theme.Colors.quiet)
    }

    /// «السعر: iPhone 16 799$، Galaxy S24 859$، الأحسن iPhone 16».
    private func spoken(_ row: ChatCompare.Row) -> String {
        let sep = lang.s("common.listSeparator")
        var parts = zip(compare.items, row.values).map { "\($0) \($1)" }
        if let best = row.best, compare.items.indices.contains(best) {
            parts.append(String(format: lang.s("chat.part.compareBest"), compare.items[best]))
        }
        return row.label + ": " + parts.joined(separator: sep)
    }

    private var sources: some View {
        SandyGroup(title: lang.s("chat.part.sources")) {
            SandyCard {
                ForEach(compare.sources, id: \.url) { source in
                    let site = source.site ?? source.url.host ?? source.url.absoluteString
                    Button { openURL(source.url) } label: { SandyRow(icon: "link", title: site) }
                        .buttonStyle(.row)
                        .accessibilityLabel(String(format: lang.s("chat.part.link"), site))
                        .accessibilityAddTraits(.isLink)
                }
            }
        }
    }
}

/// The comparison on a screen of its own, opened from under the reply.
struct ComparePage: View {
    let compare: ChatCompare

    var body: some View {
        ScrollView {
            CompareCard(compare: compare).padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(compare.title)
    }
}
