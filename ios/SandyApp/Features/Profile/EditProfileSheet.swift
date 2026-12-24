import SwiftUI

// MARK: - Editing the profile

/// His preferred name and his interests, in a Sandy sheet: the name big, the interests as chips
/// with a cross each and a field to add one. «احفظ» in the header saves; a failure says so.
struct EditProfileSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    /// Takes (preferred name, interests) and throws on failure.
    let onSave: (String, [String]) async throws -> Void

    @State private var preferredName: String
    @State private var interests: [String]
    @State private var newInterest = ""
    @State private var saving = false
    @State private var errorMessage = ""
    @FocusState private var addFieldFocused: Bool

    init(preferredName: String, interests: [String],
         onSave: @escaping (String, [String]) async throws -> Void) {
        self.onSave = onSave
        _preferredName = State(initialValue: preferredName)
        _interests = State(initialValue: interests)
    }

    private var canAdd: Bool { !newInterest.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        SandySheet(title: lang.s("profile.edit"),
                   action: SheetAction(title: lang.s("common.save"), busy: saving, run: save)) {
            if !errorMessage.isEmpty {
                SandyNotice(errorMessage, kind: .gentleWarning)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
            SheetSection(title: lang.s("profile.preferredNameEdit")) {
                TextField(lang.s("profile.namePlaceholder"), text: $preferredName)
                    .font(Theme.Typography.title)
                    .sheetField()
                    .disabled(saving)
            }
            SheetSection(title: lang.s("profile.interests"),
                         note: interests.isEmpty ? lang.s("profile.interestsHint") : nil) {
                if !interests.isEmpty {
                    ChipWrap(spacing: Theme.Spacing.sm) {
                        ForEach(interests, id: \.self) { item in
                            EditableChip(text: item) { remove(item) }
                                .transition(.scale.combined(with: .opacity))
                        }
                    }
                }
                HStack(spacing: Theme.Spacing.sm) {
                    TextField(lang.s("profile.addInterest"), text: $newInterest)
                        .focused($addFieldFocused)
                        .submitLabel(.done)
                        .onSubmit { addInterest() }
                        .disabled(saving)
                    Button { addInterest() } label: {
                        Image(systemName: "plus.circle.fill")
                            .scaledFont(Theme.Icon.lg)
                            .foregroundColor(canAdd ? Theme.Colors.accent : Theme.Colors.tertiaryText)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(.plain)
                    .disabled(!canAdd || saving)
                    .accessibilityLabel(lang.s("a11y.add"))
                }
                .sheetField()
            }
        }
    }

    private func addInterest() {
        let item = newInterest.trimmingCharacters(in: .whitespaces)
        guard !item.isEmpty, !interests.contains(item) else {
            newInterest = ""
            return
        }
        Haptics.play(.selection)
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.75).reduced) {
            interests.append(item)
        }
        newInterest = ""
        addFieldFocused = true
    }

    private func remove(_ item: String) {
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced) {
            interests.removeAll { $0 == item }
        }
    }

    private func save() {
        // One typed and not added with the plus is his too.
        let typed = newInterest.trimmingCharacters(in: .whitespaces)
        if !typed.isEmpty, !interests.contains(typed) { interests.append(typed) }
        newInterest = ""
        saving = true
        withAnimation { errorMessage = "" }
        let name = preferredName.trimmingCharacters(in: .whitespaces)
        let cleaned = interests
        Task {
            do {
                try await onSave(name, cleaned)
                Haptics.play(.success)
                dismiss()
            } catch {
                withAnimation { errorMessage = lang.s("profile.saveFailed") }
            }
            saving = false
        }
    }
}

/// An interest with a small cross to take it out, in the edit sheet.
private struct EditableChip: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String
    let onDelete: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Text(text)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.primaryText)
            Button(action: onDelete) {
                Image(systemName: "xmark")
                    .scaledFont(11, weight: .bold)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(width: 28, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(lang.s("a11y.removeInterest") + " " + text)
        }
        .padding(.leading, Theme.Spacing.md)
        .padding(.trailing, Theme.Spacing.xs)
        .background(Capsule().fill(Theme.Colors.surface))
    }
}
