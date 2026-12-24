import SwiftUI

/// A short thing opened over the screen (a row's detail, a quick choice): a card in the
/// middle that springs in, and goes on a tap outside it, on «تم», or on a swipe down.
/// Long work with typing stays a bottom sheet; this is for the small ones (owner, 14 Dec).
///
/// It is a cover with a clear background and no system animation, so it sits over the tab
/// bar and over any sheet the screen is in, and the card itself does the moving.
struct BubbleHost<Content: View>: View {
    @EnvironmentObject var lang: LanguageManager
    /// Takes the cover away, after the card has gone.
    let close: () -> Void
    @ViewBuilder let content: (_ dismiss: @escaping () -> Void) -> Content
    @State private var shown = false
    @State private var drag: CGFloat = 0

    private static var spring: Animation { .spring(response: 0.32, dampingFraction: 0.84) }

    var body: some View {
        ZStack {
            Color.black.opacity(shown ? 0.4 : 0)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                .onTapGesture { dismiss() }
                .accessibilityElement()
                .accessibilityLabel(lang.s("common.close"))
                .accessibilityAddTraits(.isButton)
                .accessibilityAction { dismiss() }
            if shown {
                ScrollView {
                    content(dismiss)
                        .padding(Theme.Spacing.lg)
                }
                .scrollBounceBehavior(.basedOnSize)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 440)
                .background(RoundedRectangle(cornerRadius: 28, style: .continuous).fill(Theme.Colors.card))
                .clipShape(RoundedRectangle(cornerRadius: 28, style: .continuous))
                .shadow(color: .black.opacity(0.25), radius: 24, y: 8)
                .padding(.horizontal, Theme.Spacing.md)
                .padding(.vertical, Theme.Spacing.xl)
                .offset(y: max(drag, 0))
                .gesture(DragGesture(minimumDistance: 12)
                    .onChanged { drag = $0.translation.height }
                    .onEnded { value in
                        if value.translation.height > 120 { dismiss() } else {
                            withAnimation(Self.spring.reduced) { drag = 0 }
                        }
                    })
                .transition(.scale(scale: 0.88).combined(with: .opacity))
                .accessibilityAddTraits(.isModal)
            }
        }
        .presentationBackground(.clear)
        .onAppear { withAnimation(Self.spring.reduced) { shown = true } }
    }

    private func dismiss() {
        guard shown else { return }
        withAnimation(Self.spring.reduced) { shown = false }
        Task { @MainActor in
            if !UIAccessibility.isReduceMotionEnabled { try? await Task.sleep(for: .milliseconds(220)) }
            close()
        }
    }
}

/// Presents the cover without the system's slide, so only the card moves.
private struct BubbleModifier<Item: Identifiable, Card: View>: ViewModifier {
    @Binding var item: Item?
    let card: (Item, @escaping () -> Void) -> Card
    @State private var presented: Item?

    func body(content: Content) -> some View {
        content
            .onChange(of: item?.id, initial: true) { _, id in
                guard (id == nil) != (presented == nil) || id != presented?.id else { return }
                withTransaction(Transaction(animation: nil).disablingAnimations()) { presented = item }
            }
            .fullScreenCover(item: $presented) { shown in
                BubbleHost(close: {
                    withTransaction(Transaction(animation: nil).disablingAnimations()) {
                        presented = nil
                        item = nil
                    }
                }, content: { dismiss in card(shown, dismiss) })
            }
    }
}

private extension Transaction {
    func disablingAnimations() -> Transaction {
        var copy = self
        copy.disablesAnimations = true
        return copy
    }
}

extension View {
    /// `item` opens a bubble card over everything; `card` gets the row and its dismiss.
    func bubble<Item: Identifiable, Card: View>(item: Binding<Item?>,
                                                @ViewBuilder card: @escaping (Item, @escaping () -> Void) -> Card)
        -> some View {
        modifier(BubbleModifier(item: item, card: card))
    }
}

/// A question for something that cannot come back (a new robot key, unlinking a board), as a
/// bubble: what happens in a line, the action in red when it removes, «إلغاء» beside it.
struct ConfirmCard: View {
    @EnvironmentObject var lang: LanguageManager
    let title: String
    var note: String?
    let action: String
    var destructive = true
    let dismiss: () -> Void
    let run: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(title)
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if let note {
                Text(note)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: Theme.Spacing.sm) {
                Button {
                    Haptics.play(.selection)
                    run()
                    dismiss()
                } label: {
                    Text(action)
                        .font(Theme.Typography.button)
                        .foregroundColor(destructive ? Theme.Colors.onFill : Theme.Colors.onAccent)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(Capsule().fill(destructive ? Theme.Colors.danger : Theme.Colors.accent))
                }
                .buttonStyle(PressScale())
                Button(action: dismiss) {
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
}

/// A question waiting to be asked in a bubble, for `.bubble(item:)` where there is no row.
struct BubbleAsk: Identifiable, Equatable {
    let id: String
}
