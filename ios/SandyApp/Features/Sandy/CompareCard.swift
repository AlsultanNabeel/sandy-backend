import SwiftUI

/// A comparison as a comparison (`compare` part): its title and one-line summary, the items as
/// columns and a row per criterion, the best cell of a row marked, and the sources as small chips
/// that open. Three or four items scroll sideways with the criteria held at the leading side;
/// VoiceOver reads it row by row. The same card under a reply, in the conversation's history and
/// on a result opened from Today.
struct CompareCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.openURL) private var openURL
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.layoutDirection) private var layoutDirection
    let compare: ChatCompare
    /// Off when the reply's own words already say it.
    var showsSummary = true
    /// Off inside another card (a result opened from Today): one card level, never two.
    var framed = true

    private var labelWidth: CGFloat { typeSize.isAccessibilitySize ? 130 : 96 }
    private var cellWidth: CGFloat { typeSize.isAccessibilitySize ? 170 : 116 }
    /// Two items share the width; more scroll.
    private var scrolls: Bool { compare.items.count > 2 || typeSize.isAccessibilitySize }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(verbatim: compare.title)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                if showsSummary, let summary = compare.summary {
                    Text(verbatim: summary)
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .lineLimit(2)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                labels
                if scrolls {
                    // A sideways scroll laid out left to right in both languages, the columns turned
                    // round in Arabic and the start at the right: an Arabic scroll view drew its
                    // columns shifted and clipped (14 Dec).
                    ScrollView(.horizontal, showsIndicators: false) {
                        columns(reversed: layoutDirection == .rightToLeft)
                            .environment(\.layoutDirection, .leftToRight)
                    }
                    .environment(\.layoutDirection, .leftToRight)
                    .defaultScrollAnchor(layoutDirection == .rightToLeft ? .trailing : .leading)
                } else {
                    columns(reversed: false)
                }
            }
            if !compare.sources.isEmpty { sources }
        }
        .padding(framed ? Theme.Spacing.md : 0)
        .background(framed ? Theme.Colors.card : .clear, in: shape)
        .overlay(shape.stroke(framed ? Theme.Colors.hairline : .clear, lineWidth: 1))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(format: lang.s("chat.part.compare"), compare.title))
    }

    private static let rowHeight: CGFloat = 44

    /// The criteria, held at the leading side while the values scroll.
    private var labels: some View {
        VStack(alignment: .leading, spacing: 0) {
            Color.clear.frame(width: labelWidth, height: Self.rowHeight)
            ForEach(Array(compare.rows.enumerated()), id: \.offset) { _, row in
                Text(verbatim: row.label)
                    .font(Theme.Typography.caption.weight(.semibold))
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
                    .frame(width: labelWidth, height: Self.rowHeight, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(Theme.Colors.hairline).frame(height: 1) }
            }
        }
        .accessibilityHidden(true)
    }

    /// `reversed`: drawn left to right for an Arabic reader, so the first item comes last.
    private func columns(reversed: Bool) -> some View {
        let order = reversed ? Array(compare.items.indices.reversed()) : Array(compare.items.indices)
        return VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                ForEach(order, id: \.self) { index in
                    let item = compare.items[index]
                    cell(reversed) {
                        Text(verbatim: item)
                            .font(Theme.Typography.callout.weight(.semibold))
                            .foregroundColor(Theme.Colors.primaryText)
                            .lineLimit(2)
                            .minimumScaleFactor(0.8)
                    }
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(compare.items.joined(separator: lang.s("common.listSeparator")))
            ForEach(Array(compare.rows.enumerated()), id: \.offset) { _, row in
                HStack(spacing: 0) {
                    ForEach(order, id: \.self) { index in
                        cell(reversed) { valueText(row.values[index], best: row.best == index) }
                    }
                }
                .overlay(alignment: .top) { Rectangle().fill(Theme.Colors.hairline).frame(height: 1) }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(rowSpoken(row))
            }
        }
    }

    @ViewBuilder
    private func cell<C: View>(_ reversed: Bool = false, @ViewBuilder _ content: () -> C) -> some View {
        if scrolls {
            // In the turned-round scroll a cell is Arabic again inside, its words from the right.
            content()
                .environment(\.layoutDirection, reversed ? .rightToLeft : .leftToRight)
                .frame(width: cellWidth, height: Self.rowHeight, alignment: reversed ? .trailing : .leading)
        } else {
            content().frame(maxWidth: .infinity, minHeight: Self.rowHeight, maxHeight: Self.rowHeight,
                            alignment: .leading)
        }
    }

    private func valueText(_ value: String, best: Bool) -> some View {
        HStack(spacing: 4) {
            if best {
                Image(systemName: "checkmark.seal.fill")
                    .font(.caption)
                    .foregroundColor(Theme.Colors.success)
            }
            Text(verbatim: value.isEmpty ? "–" : value)
                .font(Theme.Typography.body.weight(best ? .semibold : .regular))
                .foregroundColor(best ? Theme.Colors.success : Theme.Colors.primaryText)
                .lineLimit(2)
                .minimumScaleFactor(0.8)
        }
        .padding(.trailing, Theme.Spacing.sm)
    }

    /// «السعر: iPhone 16 799$، Galaxy S24 859$، الأحسن iPhone 16».
    private func rowSpoken(_ row: ChatCompare.Row) -> String {
        let sep = lang.s("common.listSeparator")
        var parts = zip(compare.items, row.values).map { "\($0) \($1)" }
        if let best = row.best, compare.items.indices.contains(best) {
            parts.append(String(format: lang.s("chat.part.compareBest"), compare.items[best]))
        }
        return row.label + ": " + parts.joined(separator: sep)
    }

    private var sources: some View {
        ChipWrap(spacing: Theme.Spacing.xs) {
            ForEach(compare.sources, id: \.url) { source in
                Button { openURL(source.url) } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "link").font(.caption2)
                        Text(verbatim: source.site ?? source.url.host ?? source.url.absoluteString)
                            .lineLimit(1)
                    }
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .padding(.horizontal, Theme.Spacing.sm)
                    .frame(minHeight: 32)
                    .background(Capsule().fill(Theme.Colors.surface))
                    .contentShape(Rectangle().inset(by: -6))
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(String(format: lang.s("chat.part.link"),
                                           source.site ?? source.url.host ?? ""))
                .accessibilityAddTraits(.isLink)
            }
        }
    }
}
