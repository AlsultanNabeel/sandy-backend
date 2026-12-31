import Charts
import SwiftUI

/// What shows under one of Sandy's replies (`ChatPart`): notes, charts and links in the order the
/// server sent them, then the buttons together in one row.
struct ChatPartsView: View {
    let parts: [ChatPart]
    /// The words shown above: a comparison's summary they already say is not said twice.
    var text = ""
    /// Off inside another card: a comparison is drawn there, not opened on its own screen.
    var framed = true
    /// Off while a reply is coming: a button would send under it.
    var enabled = true
    let onAction: (ChatPart) -> Void

    var body: some View {
        let content = parts.filter { !$0.isAction }
        let actions = parts.filter(\.isAction)
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            ForEach(Array(content.enumerated()), id: \.offset) { _, part in
                switch part {
                case .callout(let tone, let text): PartCallout(tone: tone, text: text)
                case .chart(let chart): PartChart(chart: chart)
                case .link(let url, let title, let site): PartLink(url: url, title: title, site: site)
                case .compare(let compare):
                    if framed {
                        NavigationLink { ComparePage(compare: compare) } label: {
                            Label(LanguageManager.shared.s("chat.part.openCompare"), systemImage: "chevron.forward")
                                .chip()
                        }
                        .buttonStyle(PressScale())
                    } else {
                        CompareCard(compare: compare, showsSummary: !text.contains(compare.summary ?? "\u{0}"))
                    }
                case .undo, .send, .connect: EmptyView()
                }
            }
            if !actions.isEmpty {
                PartActions(actions: actions, enabled: enabled, onAction: onAction)
            }
        }
    }
}

/// A note of its tone: to know, to watch (the only amber one), done.
private struct PartCallout: View {
    @EnvironmentObject var lang: LanguageManager
    let tone: ChatPart.Tone
    let text: String

    private var icon: String {
        switch tone {
        case .info: return "info.circle"
        case .warn: return "exclamationmark.triangle"
        case .done: return "checkmark.circle"
        }
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .symbol(Theme.Icon.md)
                .foregroundColor(tone == .warn ? Theme.Colors.warning : Theme.Colors.ice)
            Text(verbatim: text)
                .foregroundColor(Theme.Colors.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("chat.part." + tone.rawValue) + lang.s("common.listSeparator") + text)
    }
}

/// Bars or a line over the reply's numbers. In Arabic the labels run from the right, as he reads
/// (Swift Charts does not turn a category axis by itself; the pages' charts do the same).
private struct PartChart: View {
    @EnvironmentObject var lang: LanguageManager
    /// Taller with a larger text size, so the axis labels keep their room.
    @ScaledMetric(relativeTo: .body) private var height: CGFloat = 180
    let chart: ChatChart

    var body: some View {
        let order = chart.points.map(\.label).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(alignment: .firstTextBaseline) {
                Text(verbatim: chart.title)
                    .font(Theme.Typography.strong)
                    .foregroundColor(Theme.Colors.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: Theme.Spacing.sm)
                if let unit = chart.unit {
                    Text(verbatim: unit)
                        .font(Theme.Typography.quiet)
                        .foregroundColor(Theme.Colors.quiet)
                }
            }
            Chart(Array(chart.points.enumerated()), id: \.offset) { _, point in
                if chart.kind == .line {
                    LineMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.light)
                    PointMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.light)
                } else {
                    BarMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.light)
                }
            }
            .chartXScale(domain: lang.lang.layoutDirection == .rightToLeft ? order.reversed() : order)
            .frame(height: height)
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("chat.part.chart"), chart.title))
        .accessibilityValue(chart.points.map { "\($0.label) \(BoardsStore.number($0.value, unit: chart.unit))" }
            .joined(separator: lang.s("common.listSeparator")))
    }
}

/// A link from the reply: its title, else its site, else its host; it opens in the
/// browser, https only.
private struct PartLink: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.openURL) private var openURL
    let url: URL
    let title: String?
    let site: String?

    private var host: String { site ?? url.host ?? url.absoluteString }

    var body: some View {
        let name = title ?? host
        Button {
            if url.scheme?.lowercased() == "https" { openURL(url) }
        } label: {
            SandyRow(icon: "safari", title: name, detail: title == nil ? nil : host) {
                Image(systemName: "arrow.up.forward")
                    .symbol(Theme.Icon.sm)
                    .foregroundColor(Theme.Colors.quiet)
                    .flipsForRightToLeftLayoutDirection(true)
            }
        }
        .buttonStyle(.rowAction)
        .padding(.horizontal, Theme.Spacing.md)
        .cardSurface()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("chat.part.link"), name))
        .accessibilityHint(lang.s("chat.part.linkHint"))
        .accessibilityAddTraits([.isLink, .isButton])
    }
}

/// The reply's buttons side by side, one under the other when they no longer fit (a large text
/// size). The first answer to a question stands out; «تراجع» never does.
private struct PartActions: View {
    let actions: [ChatPart]
    let enabled: Bool
    let onAction: (ChatPart) -> Void

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Theme.Spacing.sm) { buttons }
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) { buttons }
        }
    }

    private var firstAnswer: Int? {
        actions.firstIndex { if case .undo = $0 { return false } else { return true } }
    }

    private var buttons: some View {
        ForEach(Array(actions.enumerated()), id: \.offset) { index, part in
            Button { onAction(part) } label: { label(part) }
                .buttonStyle(.sandy(index == firstAnswer ? .main : .second, wide: false))
                .disabled(!enabled)
        }
    }

    @ViewBuilder
    private func label(_ part: ChatPart) -> some View {
        switch part {
        case .undo(let label, _):
            Label { Text(verbatim: label) } icon: { Image(systemName: "arrow.uturn.backward") }
        case .send(let label, _):
            Text(verbatim: label)
        case .connect(let label, _, _):
            Label { Text(verbatim: label) } icon: { Image(systemName: "link") }
        case .callout, .chart, .link, .compare:
            EmptyView()
        }
    }
}
