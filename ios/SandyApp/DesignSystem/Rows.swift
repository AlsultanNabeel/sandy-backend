import SwiftUI

/// A row as every screen draws it: her ice blue symbol, what it is, a quiet second line when there
/// is one, and one thing at its end. It stands on the screen itself, with no box.
struct SandyRow<End: View>: View {
    var icon: String?
    let title: String
    var detail: String?
    /// The second line needs care.
    var warns = false
    /// Off, or done: said more quietly.
    var dimmed = false
    @ViewBuilder var end: () -> End

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            if let icon {
                Image(systemName: icon)
                    .symbol(Theme.Icon.md)
                    .foregroundColor(Theme.Colors.ice)
                    .frame(width: 28)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: title)
                    .font(Theme.Typography.body)
                    .foregroundColor(dimmed ? Theme.Colors.quiet : Theme.Colors.text)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                if let detail, !detail.isEmpty {
                    Text(verbatim: detail)
                        .font(Theme.Typography.quiet)
                        .foregroundColor(warns ? Theme.Colors.warning : Theme.Colors.quiet)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            end()
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
}

/// One choice of a list of them: the picked one carries the tick.
struct PickRow: View {
    var icon: String?
    let title: String
    var detail: String?
    let picked: Bool
    let pick: () -> Void

    var body: some View {
        Button {
            Haptics.play(.selection)
            withAnimation(Animation.sandy.reduced) { pick() }
        } label: {
            SandyRow(icon: icon, title: title, detail: detail) {
                if picked {
                    Image(systemName: "checkmark")
                        .symbol(Theme.Icon.md)
                        .foregroundColor(Theme.Colors.ice)
                        .transition(.scale.combined(with: .opacity))
                        .accessibilityHidden(true)
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(picked ? .isSelected : [])
    }
}

/// The quiet word or number at the end of a row; `isAction` when tapping the row does it.
struct RowValue: View {
    let text: String
    var isAction = false

    var body: some View {
        Text(verbatim: text)
            .font(isAction ? Theme.Typography.label : Theme.Typography.body)
            .foregroundColor(isAction ? Theme.Colors.ice : Theme.Colors.quiet)
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            .contentTransition(.numericText())
            .layoutPriority(1)
    }
}

extension SandyRow where End == RowValue? {
    init(icon: String? = nil, title: String, detail: String? = nil, value: String? = nil,
         warns: Bool = false, dimmed: Bool = false) {
        self.init(icon: icon, title: title, detail: detail, warns: warns, dimmed: dimmed) {
            value.map { RowValue(text: $0) }
        }
    }

    init(icon: String? = nil, title: String, detail: String? = nil, action: String) {
        self.init(icon: icon, title: title, detail: detail) { RowValue(text: action, isAction: true) }
    }
}

/// The quiet name over a group, with a count at its end when that says something.
struct GroupLabel: View {
    let title: String
    var value: String?

    var body: some View {
        HStack {
            Text(verbatim: title)
            Spacer(minLength: 0)
            if let value {
                Text(verbatim: value).foregroundColor(Theme.Colors.ice).contentTransition(.numericText())
            }
        }
        .font(Theme.Typography.label)
        .foregroundColor(Theme.Colors.quiet)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// A named group of a screen, a sheet or a card, and a note under it when it needs one.
struct SandyGroup<Content: View>: View {
    let title: String
    var value: String?
    var note: String?
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if !title.isEmpty { GroupLabel(title: title, value: value) }
            content()
            if let note { QuietNote(note) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A line of explanation.
struct QuietNote: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(verbatim: text)
            .font(Theme.Typography.quiet)
            .foregroundColor(Theme.Colors.quiet)
            .frame(maxWidth: .infinity, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A level he slides: what it is, where it stands in words, and the line under them.
struct SandySlider: View {
    let title: String
    let value: String
    @Binding var level: Double
    let range: ClosedRange<Double>
    let step: Double
    var editing: (Bool) -> Void = { _ in }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(verbatim: title).foregroundColor(Theme.Colors.text)
                Spacer(minLength: Theme.Spacing.sm)
                Text(verbatim: value)
                    .foregroundColor(Theme.Colors.quiet)
                    .monospacedDigit()
                    .contentTransition(.numericText())
            }
            .accessibilityHidden(true)
            Slider(value: $level, in: range, step: step, onEditingChanged: editing)
                .tint(Theme.Colors.body)
                .frame(minHeight: 44)
                .accessibilityLabel(title)
                .accessibilityValue(value)
        }
    }
}

/// Something Sandy has to say on a screen: her in a small round window, or an amber mark when it
/// needs care.
struct SandyNotice: View {
    enum Kind { case info, gentleWarning }

    let message: String
    var kind: Kind

    init(_ message: String, kind: Kind = .info) {
        self.message = message
        self.kind = kind
    }

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.md) {
            switch kind {
            case .info:
                SandyAvatar(size: 28)
            case .gentleWarning:
                Image(systemName: "exclamationmark.circle")
                    .symbol(Theme.Icon.md)
                    .foregroundColor(Theme.Colors.warning)
                    .accessibilityHidden(true)
            }
            Text(message)
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.md)
        .cardSurface()
    }
}

/// Sandy beside words or over them; `size` is how wide she is. Beside a line she is a round window
/// into her home, larger she stands there herself.
struct SandyAvatar: View {
    var size: CGFloat = 40
    var mood = "idle"
    var moves = true

    var body: some View {
        SandyFigure(size: size, look: size < 50 ? .portrait : .whole, mood: mood, moves: moves)
            // Her face is decoration; the button or message around it says what it is.
            .accessibilityHidden(true)
    }
}

// MARK: - Lists

/// A list of rows that swipe, drag or load as they show: no boxes and no lines, on the screen itself.
struct SandyList<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        List { Group { content() }.sandyListRow() }.sandyList()
    }
}

/// A row of such a list that opens a page. A list draws an arrow of its own beside a link, so the
/// link lies unseen behind the row.
struct SandyListLink<Destination: View, Label: View>: View {
    @ViewBuilder let destination: () -> Destination
    @ViewBuilder let label: () -> Label

    var body: some View {
        label()
            .background { NavigationLink { destination() } label: { EmptyView() }.opacity(0) }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)
    }
}

/// A named part of such a list.
struct SandySection<Content: View>: View {
    let title: String
    let content: () -> Content

    init(_ title: String, @ViewBuilder content: @escaping () -> Content) {
        self.title = title
        self.content = content
    }

    var body: some View {
        Section {
            content()
        } header: {
            GroupLabel(title: title)
                .textCase(nil)
                .listRowInsets(EdgeInsets(top: Theme.Spacing.lg, leading: Theme.Spacing.lg,
                                          bottom: Theme.Spacing.xs, trailing: Theme.Spacing.lg))
        }
    }
}

private extension View {
    /// A system list on her home: no boxes, no lines, the screen's own margins.
    func sandyList() -> some View {
        listStyle(.plain)
            .scrollContentBackground(.hidden)
            .background(SandyBackground())
            .environment(\.defaultMinListRowHeight, 44)
    }
}

extension View {
    /// A row of such a list (or all the rows of a section).
    func sandyListRow() -> some View {
        listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Theme.Spacing.xs, leading: Theme.Spacing.lg,
                                      bottom: Theme.Spacing.xs, trailing: Theme.Spacing.lg))
    }
}
