import Charts
import SwiftUI

/// What shows under one of Sandy's replies (`ChatPart`): notes, charts and links in the order the
/// server sent them, then the buttons together in one row.
struct ChatPartsView: View {
    let parts: [ChatPart]
    /// The words shown above: a comparison's summary they already say is not said twice.
    var text = ""
    /// Off inside another card: a comparison draws without its own.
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
                    CompareCard(compare: compare,
                                showsSummary: !text.contains(compare.summary ?? "\u{0}"), framed: framed)
                case .undo, .send, .connect: EmptyView()
                }
            }
            if !actions.isEmpty {
                PartActions(actions: actions, enabled: enabled, onAction: onAction)
            }
        }
    }
}

/// A note in the colour of its tone: blue to know, amber to watch, green for done.
private struct PartCallout: View {
    @EnvironmentObject var lang: LanguageManager
    let tone: ChatPart.Tone
    let text: String

    private var color: Color {
        switch tone {
        case .info: return Theme.Colors.accent
        case .warn: return Theme.Colors.warn
        case .done: return Theme.Colors.success
        }
    }

    private var icon: String {
        switch tone {
        case .info: return "info.circle.fill"
        case .warn: return "exclamationmark.triangle.fill"
        case .done: return "checkmark.circle.fill"
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
            Image(systemName: icon)
                .foregroundColor(color)
                .accessibilityHidden(true)
            Text(verbatim: text)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.md)
        .background(color.opacity(0.12), in: shape)
        .overlay(shape.stroke(color.opacity(0.35), lineWidth: 1))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("chat.part." + tone.rawValue) + lang.s("common.listSeparator") + text)
    }
}

extension View {
    /// A chart's number axis with every number, zero too, in the app language's digits: the default
    /// labels mixed «3,000» with «٠» in Arabic.
    func numberAxis() -> some View {
        chartYAxis {
            AxisMarks { mark in
                AxisGridLine()
                if let value = mark.as(Double.self) {
                    AxisValueLabel { Text(verbatim: AppLocale.number(value)) }
                }
            }
        }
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
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(alignment: .firstTextBaseline) {
                Text(verbatim: chart.title)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: Theme.Spacing.sm)
                if let unit = chart.unit {
                    Text(verbatim: unit)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            }
            Chart(Array(chart.points.enumerated()), id: \.offset) { _, point in
                if chart.kind == .line {
                    LineMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.accent)
                    PointMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.accent)
                } else {
                    BarMark(x: .value(chart.title, point.label), y: .value(chart.unit ?? chart.title, point.value))
                        .foregroundStyle(Theme.Colors.accent)
                }
            }
            .chartXScale(domain: lang.lang.layoutDirection == .rightToLeft ? order.reversed() : order)
            .numberAxis()
            .frame(height: height)
        }
        .padding(Theme.Spacing.md)
        .background(Theme.Colors.card, in: shape)
        .overlay(shape.stroke(Theme.Colors.hairline, lineWidth: 1))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(String(format: lang.s("chat.part.chart"), chart.title))
        .accessibilityValue(chart.points.map { "\($0.label) \(BoardsStore.number($0.value, unit: chart.unit))" }
            .joined(separator: lang.s("common.listSeparator")))
    }
}

/// A link from the reply as a card: its title, else its site, else its host; it opens in the
/// browser, https only.
private struct PartLink: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.openURL) private var openURL
    let url: URL
    let title: String?
    let site: String?

    private var host: String { site ?? url.host ?? url.absoluteString }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
        let name = title ?? host
        Button {
            if url.scheme?.lowercased() == "https" { openURL(url) }
        } label: {
            HStack(spacing: Theme.Spacing.sm) {
                Image(systemName: "safari")
                    .foregroundColor(Theme.Colors.accent)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: name)
                        .font(Theme.Typography.callout.weight(.semibold))
                        .foregroundColor(Theme.Colors.primaryText)
                        .multilineTextAlignment(.leading)
                        .lineLimit(2)
                    if title != nil {
                        Text(verbatim: host)
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.tertiaryText)
                            .lineLimit(1)
                    }
                }
                Spacer(minLength: 0)
                Image(systemName: "arrow.up.forward")
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .flipsForRightToLeftLayoutDirection(true)
                    .accessibilityHidden(true)
            }
            .padding(Theme.Spacing.md)
            .frame(minHeight: 44)
            .background(Theme.Colors.card, in: shape)
            .overlay(shape.stroke(Theme.Colors.hairline, lineWidth: 1))
            .contentShape(shape)
        }
        .buttonStyle(.plain)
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
                .buttonStyle(PartButtonStyle(prominent: index == firstAnswer))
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

/// A pill at least 44 points high.
private struct PartButtonStyle: ButtonStyle {
    let prominent: Bool
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Theme.Typography.button)
            .foregroundColor(prominent ? Theme.Colors.onAccent : Theme.Colors.primaryText)
            .lineLimit(2)
            .multilineTextAlignment(.center)
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(minHeight: 44)
            .background(prominent ? Theme.Colors.accent : Theme.Colors.surface, in: Capsule())
            .opacity(isEnabled ? (configuration.isPressed ? 0.7 : 1) : 0.45)
            .contentShape(Capsule())
    }
}
