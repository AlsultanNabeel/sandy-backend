import SwiftUI

/// A new name for one thing (a chat, a device, a board), in a bubble: the field is focused,
/// «احفظ» saves and closes, a tap outside leaves it as it was.
struct RenameCard: View {
    @EnvironmentObject var lang: LanguageManager
    let heading: String
    let placeholder: String
    let current: String
    let dismiss: () -> Void
    let save: (String) -> Void
    @State private var text = ""
    @FocusState private var typing: Bool

    private var name: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(heading)
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
                .accessibilityAddTraits(.isHeader)
            TextField(placeholder, text: $text)
                .focused($typing)
                .submitLabel(.done)
                .onSubmit(done)
                .sheetField()
            BubbleActions(title: lang.s("common.save"), enabled: !name.isEmpty && name != current,
                          cancel: dismiss, run: done)
        }
        .onAppear {
            text = current
            typing = true
        }
    }

    private func done() {
        guard !name.isEmpty else { return }
        if name != current {
            save(name)
            Haptics.play(.success)
        }
        dismiss()
    }
}
