import SwiftUI

/// A long piece of work opened from the bottom, in Sandy's look (owner, 14 Dec): her own header
/// (a close button, the title, one action), the content on one flat colour, no stock Form.
/// Small things open as a bubble in the middle instead (`.bubble(item:)`).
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
                        .padding(Theme.Spacing.lg)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .scrollDismissesKeyboard(.interactively)
            } else {
                content()
            }
        }
        .background(Theme.Colors.card.ignoresSafeArea())
        .presentationDetents(detents)
        .presentationDragIndicator(.visible)
    }

    private var header: some View {
        ZStack {
            Text(title)
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
                .padding(.horizontal, 96)
                .accessibilityAddTraits(.isHeader)
            HStack {
                Button { dismiss() } label: {
                    Image(systemName: "xmark")
                        .scaledFont(15, weight: .semibold)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .frame(width: 36, height: 36)
                        .background(Circle().fill(Theme.Colors.surface))
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("common.close"))
                Spacer()
                if let action, let symbol = action.symbol {
                    Button(action: action.run) {
                        Image(systemName: symbol)
                            .scaledFont(16, weight: .semibold)
                            .foregroundColor(Theme.Colors.onAccent)
                            .frame(width: 36, height: 36)
                            .background(Circle().fill(Theme.Colors.accent))
                            .frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(PressScale())
                    .accessibilityLabel(action.title)
                } else if let action {
                    Button(action: action.run) {
                        Group {
                            if action.busy { LoadingDots() } else { Text(action.title) }
                        }
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.onAccent)
                        .padding(.horizontal, Theme.Spacing.md)
                        .frame(minHeight: 36)
                        .background(Capsule().fill(Theme.Colors.accent))
                        .opacity(action.enabled ? 1 : 0.4)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(PressScale())
                    .disabled(!action.enabled || action.busy)
                }
            }
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.top, Theme.Spacing.md)
    }
}

/// The one action a sheet's header carries («احفظ», «راجع»).
struct SheetAction {
    let title: String
    /// Drawn as this icon alone, the title read by VoiceOver.
    var symbol: String?
    var enabled = true
    var busy = false
    let run: () -> Void
}

/// A titled group in a sheet or a bubble: a small title over its content.
struct SheetSection<Content: View>: View {
    let title: String
    var note: String?
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if !title.isEmpty {
                Text(title)
                    .scaledFont(13, weight: .semibold, design: .rounded)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .accessibilityAddTraits(.isHeader)
            }
            content()
            if let note {
                Text(note)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

extension View {
    /// A field in a sheet or a bubble: flat, rounded, at least 44 points tall.
    func sheetField() -> some View {
        font(Theme.Typography.body)
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                .fill(Theme.Colors.surface))
    }
}

/// A bubble's two buttons: the action filled, «إلغاء» beside it.
struct BubbleActions: View {
    @EnvironmentObject var lang: LanguageManager
    let title: String
    var enabled = true
    var busy = false
    let cancel: () -> Void
    let run: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Button(action: run) {
                Group {
                    if busy { LoadingDots() } else { Text(title) }
                }
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.onAccent)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Theme.Colors.accent))
                .opacity(enabled ? 1 : 0.4)
            }
            .buttonStyle(PressScale())
            .disabled(!enabled || busy)
            Button(action: cancel) {
                Text(lang.s("common.cancel"))
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.primaryText)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(Capsule().fill(Theme.Colors.surface))
            }
            .buttonStyle(PressScale())
        }
    }
}
