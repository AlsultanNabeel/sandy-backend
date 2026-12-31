import SwiftUI

/// The ask bar on Today is to take the keyboard as soon as it is there (the quick-add shortcut and
/// widget).
@MainActor
final class AskFocus: ObservableObject {
    static let shared = AskFocus()
    @Published var wanted = false
}

/// «شو بدك؟»: one field for everything, at the top of Today. What he writes goes to her in the
/// chat, where the answer is; with nothing written its end is the way to talk to her. Starts of
/// sentences show only while it is focused, and change with the time of day.
struct AskBar: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var asked = AskFocus.shared
    @State private var text = ""
    @FocusState private var focused: Bool

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
            HStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("today.ask"), text: $text, axis: .vertical)
                    .lineLimit(1...4)
                    .focused($focused)
                    .submitLabel(.send)
                    .onChange(of: text) { was, now in
                        guard let line = Self.sent(was, now) else { return }
                        text = line
                        send()
                    }
                    .accessibilityIdentifier("ask")
                if trimmed.isEmpty {
                    TalkButton(place: "today")
                } else {
                    Button(action: send) { Image(systemName: "arrow.up").roundButton(true) }
                        .buttonStyle(PressScale())
                        .accessibilityLabel(lang.s("a11y.send"))
                        .accessibilityIdentifier("send")
                }
            }
            .writingField(focused)
            if focused && text.isEmpty {
                suggestions.transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(Animation.sandy.reduced, value: focused)
        .animation(Animation.sandy.reduced, value: trimmed.isEmpty)
        .onChange(of: asked.wanted, initial: true) { _, wanted in
            guard wanted else { return }
            focused = true
            asked.wanted = false
        }
    }

    /// The keyboard's own «send»: a field that grows takes it as a new line, and says no submit.
    /// The line to send when that is what was pressed, a word put right on the way included.
    static func sent(_ was: String, _ now: String) -> String? {
        let lines = { (text: String) in text.filter(\.isNewline).count }
        guard lines(now) == lines(was) + 1 else { return nil }
        if now.last?.isNewline == true { return String(now.dropLast()) }
        return now.count == was.count + 1 ? was : nil
    }

    /// The hour's part of the day: the starts he is likely to want then.
    static func suggestionsKey(hour: Int) -> String {
        switch hour {
        case 5..<12: return "today.suggest.morning"
        case 12..<17: return "today.suggest.afternoon"
        case 17..<23: return "today.suggest.evening"
        default: return "today.suggest.night"
        }
    }

    /// Starts of sentences Sandy understands: they teach what the field can do. They wrap,
    /// so none is ever cut at the edge.
    private var suggestions: some View {
        let key = Self.suggestionsKey(hour: Calendar.current.component(.hour, from: Date()))
        return ChipWrap(spacing: Theme.Spacing.sm) {
            ForEach(lang.list(key), id: \.self) { start in
                Button {
                    Haptics.play(.selection)
                    text = start + " "
                    focused = true
                } label: {
                    Text(start).chip()
                }
                .buttonStyle(PressScale())
            }
        }
    }

    private func send() {
        guard !trimmed.isEmpty else { return }
        ChatPrefill.shared.say(trimmed)
        text = ""
        focused = false
    }
}
