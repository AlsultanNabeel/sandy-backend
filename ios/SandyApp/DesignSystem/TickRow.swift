import SwiftUI

/// A thing to do as every list draws it: the box that ticks it first, what it is with what there is
/// to say under it, and what stands at its end (its time, how many). A tap on the rest opens it.
/// What ticks nothing (it repeats, it is a message on its way) has its symbol in the box's place.
struct TickRow<End: View>: View {
    let text: String
    var details: [AttributedString] = []
    var icon: String?
    var checked = false
    /// Done, and said so: a habit kept today is ticked and not struck.
    var struck = false
    @Binding var ticking: Bool
    let tick: () -> Void
    let open: () -> Void
    @ViewBuilder let end: () -> End

    var body: some View {
        let done = struck || ticking
        HStack(spacing: Theme.Spacing.xs) {
            if let icon {
                Image(systemName: icon).symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.ice)
                    .frame(width: 44, height: 44)
                    .accessibilityHidden(true)
            } else {
                TickBox(checked: checked, ticking: $ticking, action: tick)
            }
            HStack(spacing: Theme.Spacing.sm) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: text)
                        .foregroundColor(checked || done ? Theme.Colors.quiet : Theme.Colors.text)
                        .strikethrough(done, color: Theme.Colors.quiet)
                        .fixedSize(horizontal: false, vertical: true)
                    ForEach(details, id: \.self) { line in
                        Text(line).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet).lineLimit(2)
                    }
                }
                Spacer(minLength: 0)
                end()
            }
            .padding(.vertical, Theme.Spacing.sm)
            .frame(minHeight: 56)
            .contentShape(Rectangle())
            .onTapGesture(perform: open)
        }
        // The box stands where a symbol would, not its 44 points to the finger.
        .padding(.leading, -Theme.Spacing.sm)
    }
}

/// The quiet marks at a row's end: a time (amber once it has passed), a flag, a bell that rings on.
struct RowMarks: View {
    var time: String?
    var late = false
    var important = false
    var alarm = false

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            if important { mark("flag", Theme.Colors.ice) }
            if alarm { mark("alarm", Theme.Colors.quiet) }
            if let time {
                Text(verbatim: time)
                    .font(Theme.Typography.quiet)
                    .foregroundColor(late ? Theme.Colors.warning : Theme.Colors.quiet)
                    .lineLimit(1)
            }
        }
        .layoutPriority(1)
    }

    private func mark(_ icon: String, _ color: Color) -> some View {
        Image(systemName: icon).symbol(Theme.Icon.sm).foregroundColor(color)
    }
}
