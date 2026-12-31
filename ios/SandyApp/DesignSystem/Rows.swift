import SwiftUI

/// A row as every screen draws it: her ice blue symbol, what it is, a quiet second line when there
/// is one, and one thing at its end. Rows stand together in a card (`SandyCard`, `CardRows`).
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
        HStack(spacing: Theme.Spacing.gap) {
            if let icon {
                RowIcon(name: icon, size: Theme.Icon.md)
                    .foregroundColor(Theme.Colors.ice)
                    .frame(width: SandyCardLine.icon)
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
        .padding(.vertical, Theme.Spacing.sm)
        .frame(minHeight: 56)
        .contentShape(Rectangle())
    }
}

/// What a row, a tile or a shortcut is, as a picture: a symbol, always in outline, or her own head
/// where it is about her robot.
struct RowIcon: View {
    static let her = "sandy"
    let name: String
    let size: CGFloat

    var body: some View {
        Group {
            if name == Self.her { SandyMark(width: size * 1.2) } else {
                Image(systemName: name.hasSuffix(".fill") ? String(name.dropLast(5)) : name).symbol(size)
            }
        }
        .accessibilityHidden(true)
    }
}

/// The quiet arrow at the end of a row that opens something.
struct RowArrow: View {
    var body: some View {
        Image(systemName: "chevron.forward")
            .symbol(13, weight: .semibold)
            .foregroundColor(Theme.Colors.quiet)
            .accessibilityHidden(true)
    }
}

/// A whole row that is pressed: it lights under the finger, and says with an arrow when it opens
/// something.
struct RowPress: ButtonStyle {
    var opens = true

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: Theme.Spacing.sm) {
            configuration.label
            if opens { RowArrow() }
        }
        .contentShape(Rectangle())
        // Out to the edges of the card, which cuts it at its corners.
        .background {
            Theme.Colors.pressed.opacity(configuration.isPressed ? 1 : 0).padding(.horizontal, -Theme.Spacing.md)
        }
        .animation(Animation.easeOut(duration: configuration.isPressed ? 0.05 : 0.3).reduced,
                   value: configuration.isPressed)
    }
}

extension ButtonStyle where Self == RowPress {
    /// A row that opens a screen or a card.
    static var row: RowPress { RowPress() }
    /// A row that does its thing at once.
    static var rowAction: RowPress { RowPress(opens: false) }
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
        .buttonStyle(.rowAction)
        .accessibilityAddTraits(picked ? .isSelected : [])
    }
}

/// The quiet word or number at the end of a row; `isAction` when tapping the row does it.
struct RowValue: View {
    let text: String
    var isAction = false

    var body: some View {
        Text(verbatim: text)
            .font(isAction ? Theme.Typography.label : Theme.Typography.quiet)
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

// MARK: - Groups

/// The name over a group of rows, with a count or a way to all of it at its end.
struct GroupHead<End: View>: View {
    let title: String
    @ViewBuilder var end: () -> End

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Text(verbatim: title)
                .font(Theme.Typography.heading)
                .foregroundColor(Theme.Colors.eye)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Spacer(minLength: 0)
            end()
        }
        .frame(minHeight: 28)
    }
}

extension GroupHead where End == GroupValue? {
    init(title: String, value: String? = nil) {
        self.init(title: title) { value.map { GroupValue(text: $0) } }
    }
}

/// A count at the end of a group's name.
struct GroupValue: View {
    let text: String

    var body: some View {
        Text(verbatim: text)
            .font(Theme.Typography.quiet)
            .foregroundColor(Theme.Colors.quiet)
            .contentTransition(.numericText())
    }
}

/// «كله» at the end of a group's name: the way to all of it.
struct GroupMore: View {
    let title: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(verbatim: title)
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.ice)
                .frame(minWidth: 44, minHeight: 44, alignment: .trailing)
                .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .padding(.vertical, -Theme.Spacing.sm)
    }
}

/// A hairline between two rows of a card, from where their words start.
struct SandyCardLine: View {
    /// How wide a row's symbol stands.
    static let icon: CGFloat = 28
    var icons = true

    var body: some View {
        Theme.Colors.line
            .frame(height: 1)
            .padding(.leading, icons ? Self.icon + Theme.Spacing.gap : 0)
            .accessibilityHidden(true)
    }
}

/// Rows that belong together, in one card with a hairline between each two.
struct SandyCard<Content: View>: View {
    /// The rows start with a symbol, and the lines after it.
    var icons = true
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Group(subviews: content()) { rows in
                ForEach(rows) { row in
                    row
                        .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
                        .overlay(alignment: .top) {
                            if row.id != rows.first?.id { SandyCardLine(icons: icons) }
                        }
                        .padding(.horizontal, Theme.Spacing.md)
                        .transition(.opacity)
                }
            }
        }
        .cardSurface()
    }
}

/// A named card of rows, and a note under it when it needs one.
struct CardGroup<Content: View>: View {
    let title: String
    var value: String?
    var note: String?
    var icons = true
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
            if !title.isEmpty { GroupHead(title: title, value: value) }
            SandyCard(icons: icons, content: content)
            if let note { QuietNote(note) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A named part of a screen that is not rows: words and a button, tiles.
struct PageGroup<Content: View>: View {
    let title: String
    var note: String?
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
            if !title.isEmpty { GroupHead(title: title) }
            content()
            if let note { QuietNote(note) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// What a field or a choice in a form is, quietly over it, and a note under it.
struct SandyGroup<Content: View>: View {
    let title: String
    var note: String?
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if !title.isEmpty { GroupLabel(title: title) }
            content()
            if let note { QuietNote(note) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The quiet name over a field, or over one part of a card.
struct GroupLabel: View {
    let title: String

    var body: some View {
        Text(verbatim: title)
            .font(Theme.Typography.label)
            .foregroundColor(Theme.Colors.quiet)
            .accessibilityAddTraits(.isHeader)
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

/// A list of rows that swipe or load as they show. What is not a card's row stands on the screen
/// itself; rows join a card with `CardRows` or `cardRow`.
struct SandyList<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        List { Group { content() }.looseRow() }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .background(SandyBackground())
            .environment(\.defaultMinListRowHeight, 44)
            .contentMargins(.bottom, Theme.Spacing.xl, for: .scrollContent)
    }
}

/// Rows of such a list in one card.
struct CardRows<Item: Identifiable, Row: View>: View {
    let items: [Item]
    var icons = true
    @ViewBuilder let row: (Item) -> Row

    init(_ items: [Item], icons: Bool = true, @ViewBuilder row: @escaping (Item) -> Row) {
        self.items = items
        self.icons = icons
        self.row = row
    }

    var body: some View {
        ForEach(items) { item in
            row(item).cardRow(first: item.id == items.first?.id, last: item.id == items.last?.id, icons: icons)
        }
    }
}

/// A row of such a list that opens a page. A list draws an arrow of its own beside a link, so the
/// link lies unseen behind the row.
struct SandyListLink<Destination: View, Label: View>: View {
    @ViewBuilder let destination: () -> Destination
    @ViewBuilder let label: () -> Label

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            label()
            RowArrow()
        }
        .background { NavigationLink { destination() } label: { EmptyView() }.opacity(0) }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
    }
}

/// A named part of such a list: its name, then its rows.
struct SandySection<Content: View>: View {
    let title: String
    let content: () -> Content

    init(_ title: String, @ViewBuilder content: @escaping () -> Content) {
        self.title = title
        self.content = content
    }

    var body: some View {
        Section {
            // A row and not the section's header, which a plain list pins to the top on a grey ground.
            GroupHead(title: title).padding(.top, Theme.Spacing.lg).padding(.bottom, Theme.Spacing.xs)
            content()
        }
    }
}

extension View {
    /// A row on the screen itself: no box, the screen's own margins.
    fileprivate func looseRow() -> some View {
        listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Theme.Spacing.xs, leading: Theme.Spacing.lg,
                                      bottom: Theme.Spacing.xs, trailing: Theme.Spacing.lg))
    }

    /// A row of a list that stands in a card: alone in it, or the first, the last or one between.
    /// `inCard` false leaves it on the screen itself, for lists whose lines are of both kinds.
    func cardRow(first: Bool = true, last: Bool = true, icons: Bool = true, inCard: Bool = true) -> some View {
        let side = Theme.Spacing.lg + (inCard ? Theme.Spacing.md : 0)
        let top = first ? Theme.Corner.card : 0
        let bottom = last ? Theme.Corner.card : 0
        return frame(maxWidth: .infinity, minHeight: inCard ? 56 : 0, alignment: .leading)
            .listRowInsets(EdgeInsets(top: 0, leading: side, bottom: 0, trailing: side))
            .listRowBackground(
                UnevenRoundedRectangle(topLeadingRadius: top, bottomLeadingRadius: bottom,
                                       bottomTrailingRadius: bottom, topTrailingRadius: top, style: .continuous)
                    .fill(inCard ? Theme.Colors.surface1 : .clear)
                    .overlay(alignment: .bottom) {
                        if !last && inCard { SandyCardLine(icons: icons).padding(.horizontal, Theme.Spacing.md) }
                    }
                    .padding(.horizontal, Theme.Spacing.lg))
    }
}
