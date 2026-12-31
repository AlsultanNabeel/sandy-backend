import SwiftUI

// MARK: - صف الرسالة (فقاعة)

/// One line of the talk: his in a bubble, hers as words on the screen with her face beside them.
/// Equatable on its inputs so SwiftUI skips unchanged rows while a
/// reply streams into the last one.
struct ChatBubbleRow: View, Equatable {
    let isUser: Bool
    let text: String
    var failed = false
    var attachments: [ChatAttachment] = []
    /// A fill the reply named: «خليني أشوف» under it, the app's own button.
    var liveJob: String?
    /// The pages the reply made or changed: «open the page» under it.
    var boards: [ChatBoardLink] = []
    /// Background work the reply started: a card for each under it.
    var jobs: [String] = []
    /// How her face is beside her newest line; beside the older ones it stands still.
    var mood: String?

    /// What her face takes at the start of a line: what belongs to the line starts after it.
    static let beside: CGFloat = 32 + Theme.Spacing.gap

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.gap) {
            if !isUser { SandyAvatar(size: 32, mood: mood ?? "idle", moves: mood != nil) }
            said
        }
    }

    private var said: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            // Photos and drawn images, then documents, then the words.
            ForEach(attachments.filter(\.isImage)) { AttachmentPicture(attachment: $0) }
            ForEach(attachments.filter { !$0.isImage }) { AttachmentFileChip(attachment: $0) }
            if !text.isEmpty { bubble }
            if !isUser {
                if let liveJob {
                    way(on: "chat.watchFill", "eye") { DeepLinkRouter.shared.ask(.browserLive(liveJob)) }
                }
                ForEach(jobs, id: \.self) { JobCard(id: $0) }
                ForEach(boards, id: \.id) { page in
                    way(on: "chat.openPage", "rectangle.grid.1x2") { DeepLinkRouter.shared.ask(.board(page.id)) }
                        .accessibilityHint(page.title)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.trailing, isUser ? Theme.Spacing.xxl : 0)
    }

    private func way(on title: String, _ icon: String, _ go: @escaping () -> Void) -> some View {
        Button(action: go) { Label(LanguageManager.shared.s(title), systemImage: icon).chip() }
            .buttonStyle(PressScale())
    }

    @ViewBuilder
    private var bubble: some View {
        if isUser { userBubble } else { reply }
    }

    /// Sandy's words, read from their Markdown (links tappable: a site to sign in to,
    /// «Sandy's browser», a source).
    private var reply: some View {
        MarkdownText(text: text)
            .padding(.top, 3)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(LanguageManager.shared.s("a11y.fromSandy"))
            .accessibilityHint(LanguageManager.shared.s("a11y.messageHint"))
    }

    private var userBubble: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Corner.card, style: .continuous)
        return Text(AttributedString(text))
            .foregroundColor(Theme.Colors.eye)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.gap)
            .background(shape.fill(Theme.Colors.surface2))
            .overlay { if failed { shape.strokeBorder(Theme.Colors.warning, lineWidth: 1.5) } }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(LanguageManager.shared.s("a11y.fromYou")
                                + LanguageManager.shared.s("common.listSeparator") + text)
            .accessibilityValue(failed ? LanguageManager.shared.s("a11y.failed") : "")
            .accessibilityHint(LanguageManager.shared.s("a11y.messageHint"))
    }
}

/// A message opened so part of it can be picked and copied.
struct SelectableMessage: Identifiable {
    let id = UUID()
    let text: String
}

struct SelectTextSheet: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String

    var body: some View {
        SandySheet(title: lang.s("chat.selectText"), scrolls: false) {
            SelectableText(text: text)
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.top, Theme.Spacing.md)
        }
    }
}

/// Read-only text where any part can be selected (SwiftUI's own selection takes all of it).
private struct SelectableText: UIViewRepresentable {
    let text: String

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.isSelectable = true
        view.backgroundColor = .clear
        view.font = NavigationLook.uiFont(17, .regular, .body)
        view.adjustsFontForContentSizeCategory = true
        view.textColor = UIColor(Theme.Colors.text)
        view.tintColor = UIColor(Theme.Colors.light)
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        view.text = text
    }
}

/// While she works on it: what she is doing in words, or her short lines when it takes long.
struct TypingIndicator: View {
    @EnvironmentObject var lang: LanguageManager
    /// What she is doing while a tool runs.
    var activity = ""
    /// A long wait: after a few seconds her short lines take the dots' place.
    @State private var long = false

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.gap) {
            SandyAvatar(size: 32, mood: "thinking")
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                if !activity.isEmpty {
                    Text(activity)
                        .foregroundColor(Theme.Colors.quiet)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentTransition(.opacity)
                        .accessibilityAddTraits(.updatesFrequently)
                }
                if activity.isEmpty && long { SandyWaiting(compact: true, showsFace: false) } else { LoadingDots() }
            }
            .frame(minHeight: 32)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(Animation.sandy.reduced, value: activity)
        .animation(Animation.sandy.reduced, value: long)
        .task {
            try? await Task.sleep(for: .seconds(3))
            long = true
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("chat.typingA11y"))
    }
}
