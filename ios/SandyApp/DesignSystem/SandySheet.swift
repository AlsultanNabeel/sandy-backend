import SwiftUI

/// Work opened from the bottom: its title where a screen's is, the content, and its one action as
/// the main button under it, by the thumb. A small thing (a question, a row's detail) opens as
/// high as it needs instead: `.smallSheet(item:)`.
struct SandySheet<Content: View>: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let title: String
    var action: SheetAction?
    var detents: Set<PresentationDetent> = [.medium, .large]
    /// False when the content scrolls by itself (a list).
    var scrolls = true
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            header
            if scrolls {
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.Spacing.lg) { content() }
                        .padding(.horizontal, Theme.Spacing.lg)
                        .padding(.vertical, Theme.Spacing.md)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .scrollDismissesKeyboard(.interactively)
            } else {
                content()
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if let action {
                SandyButton(title: action.title, isLoading: action.busy, action: action.run)
                    .disabled(!action.enabled)
                    .padding(.horizontal, Theme.Spacing.lg)
                    .padding(.vertical, Theme.Spacing.sm)
                    .background(Theme.Colors.surface1.ignoresSafeArea())
            }
        }
        .sheetLook()
        .presentationDetents(detents)
    }

    private var header: some View {
        HStack(spacing: Theme.Spacing.sm) {
            SheetTitle(title)
            Spacer(minLength: 0)
            Button { dismiss() } label: { Image(systemName: "xmark").cornerButton(Theme.Colors.surface2) }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("common.close"))
        }
        .padding(.leading, Theme.Spacing.lg)
        .padding(.trailing, Theme.Spacing.sm)
        .padding(.top, Theme.Spacing.lg)
    }
}

/// The one action of a sheet («احفظ», «راجع»).
struct SheetAction {
    let title: String
    var enabled = true
    var busy = false
    let run: () -> Void
}

/// The title of a sheet, small or large.
struct SheetTitle: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(verbatim: text)
            .font(Theme.Typography.heading)
            .foregroundColor(Theme.Colors.eye)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

extension View {
    /// Her card's blue behind a sheet, its wide top corners and the handle to pull it down by.
    func sheetLook() -> some View {
        environment(\.onSheet, true)
            .presentationBackground(Theme.Colors.surface1)
            .presentationCornerRadius(Theme.Corner.sheet)
            .presentationDragIndicator(.visible)
    }
}

// MARK: - As high as it needs

/// Holds a small sheet's content and opens as high as that is, up to the whole screen, where it
/// scrolls.
struct FittedSheet<Content: View>: View {
    @ViewBuilder let content: () -> Content
    @State private var height: CGFloat = 280

    var body: some View {
        ScrollView {
            content()
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.top, Theme.Spacing.xl)
                .padding(.bottom, Theme.Spacing.md)
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .sheetLook()
        .presentationDetents([.height(height)])
    }
}

private struct SmallSheet<Item: Identifiable, Card: View>: ViewModifier {
    @EnvironmentObject private var state: AppState
    @EnvironmentObject private var lang: LanguageManager
    @Binding var item: Item?
    let card: (Item, @escaping () -> Void) -> Card

    func body(content: Content) -> some View {
        content.sheet(item: $item) { shown in
            FittedSheet { card(shown) { item = nil } }
                .environmentObject(state)
                .environmentObject(lang)
        }
    }
}

extension View {
    /// `item` opens a small sheet; `card` gets it and what closes it.
    func smallSheet<Item: Identifiable, Card: View>(
        item: Binding<Item?>, @ViewBuilder card: @escaping (Item, @escaping () -> Void) -> Card
    ) -> some View {
        modifier(SmallSheet(item: item, card: card))
    }
}

/// A question with no row of its own, for `.smallSheet(item:)`.
struct Ask: Identifiable, Equatable {
    let id: String
}

/// The end of a small sheet: its action, and the way out under it.
struct SheetActions: View {
    @EnvironmentObject var lang: LanguageManager
    let title: String
    var enabled = true
    var busy = false
    let cancel: () -> Void
    let run: () -> Void

    var body: some View {
        VStack(spacing: Theme.Spacing.xs) {
            SandyButton(title: title, isLoading: busy, action: run).disabled(!enabled)
            Button(lang.s("common.cancel"), action: cancel).buttonStyle(.sandyLink)
        }
    }
}

/// A question before something that cannot come back (a new robot key, unlinking a board): what
/// happens in a line, the action, and the way out.
struct ConfirmCard: View {
    let title: String
    var note: String?
    let action: String
    let dismiss: () -> Void
    let run: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(title)
            if let note {
                Text(note)
                    .foregroundColor(Theme.Colors.quiet)
                    .fixedSize(horizontal: false, vertical: true)
            }
            SheetActions(title: action, cancel: dismiss) {
                Haptics.play(.selection)
                run()
                dismiss()
            }
        }
    }
}
