import SwiftUI

/// A new name for one thing (a chat, a device, a board, a city, a remote button), in a small sheet:
/// the field is focused, «احفظ» saves and closes, leaving it changes nothing.
struct RenameCard: View {
    @EnvironmentObject var lang: LanguageManager
    let heading: String
    let placeholder: String
    let current: String
    /// A line under the heading, when the name needs a word of why.
    var note: String?
    /// The button's word when it is not «احفظ».
    var actionTitle: String?
    let dismiss: () -> Void
    let save: (String) -> Void
    @State private var text = ""
    @FocusState private var typing: Bool

    private var name: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(heading)
            if let note { QuietNote(note) }
            TextField(placeholder, text: $text)
                .focused($typing)
                .submitLabel(.done)
                .onSubmit(done)
                .sandyField()
            SheetActions(title: actionTitle ?? lang.s("common.save"), enabled: !name.isEmpty && name != current,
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
