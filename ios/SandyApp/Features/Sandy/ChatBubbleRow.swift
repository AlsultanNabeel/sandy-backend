import SwiftUI

// MARK: - صف الرسالة (فقاعة)

/// Layout constants shared by the chat rows and input bar.
enum ChatMetrics {
    /// Round buttons in the input bar (live call, send).
    static let control: CGFloat = 40
    static let avatar: CGFloat = 28
    /// Minimum empty space beside a bubble, so it never spans the full width.
    static let bubbleGutter: CGFloat = 40
}

/// One bubble. Equatable on its inputs so SwiftUI skips unchanged rows while a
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
    /// The last line: her face moves there only, not beside every reply above it.
    var newest = false

    var body: some View {
        if isUser {
            HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
                Spacer(minLength: ChatMetrics.bubbleGutter)
                content
            }
        } else {
            // Sandy's reply has no bubble: the whole width, so tables and code have room.
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                SandyAvatar(size: ChatMetrics.avatar, mood: .happy, animated: newest)
                content.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// Photos and drawn images, then documents, then the words.
    private var content: some View {
        VStack(alignment: isUser ? .trailing : .leading, spacing: Theme.Spacing.xs) {
            ForEach(attachments.filter(\.isImage)) { AttachmentPicture(attachment: $0) }
            ForEach(attachments.filter { !$0.isImage }) { AttachmentFileChip(attachment: $0) }
            if !text.isEmpty { bubble }
            if let liveJob, !isUser {
                Button {
                    DeepLinkRouter.shared.ask(.browserLive(liveJob))
                } label: {
                    Label(LanguageManager.shared.s("chat.watchFill"), systemImage: "eye")
                        .font(Theme.Typography.caption.weight(.semibold))
                }
                .buttonStyle(.bordered)
            }
            if !isUser { ForEach(jobs, id: \.self) { JobCard(id: $0) } }
            if !isUser {
                ForEach(boards, id: \.id) { page in
                    Button {
                        DeepLinkRouter.shared.ask(.board(page.id))
                    } label: {
                        Label(LanguageManager.shared.s("chat.openPage"), systemImage: "rectangle.grid.1x2")
                            .font(Theme.Typography.caption.weight(.semibold))
                    }
                    .buttonStyle(.bordered)
                    .accessibilityHint(page.title)
                }
            }
        }
    }

    @ViewBuilder
    private var bubble: some View {
        if isUser { userBubble } else { reply }
    }

    /// Sandy's words, read from their Markdown (links tappable: a site to sign in to,
    /// «Sandy's browser», a source).
    private var reply: some View {
        MarkdownText(text: text)
            .padding(.top, 2)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(LanguageManager.shared.s("a11y.fromSandy"))
            .accessibilityHint(LanguageManager.shared.s("a11y.messageHint"))
    }

    private var userBubble: some View {
        Text(AttributedString(text))
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.primaryText)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(Theme.Spacing.md)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                .fill(Theme.Colors.surface))
            .overlay {
                if failed {
                    RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                        .stroke(Theme.Colors.warn, lineWidth: 1.5)
                }
            }
            .overlay(alignment: .bottomLeading) {
                if failed {
                    Image(systemName: "exclamationmark.circle.fill")
                        .foregroundColor(Theme.Colors.warn)
                        .offset(x: -6, y: 6)
                        .accessibilityHidden(true)
                }
            }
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
                .padding(Theme.Spacing.md)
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
        view.font = UIFont.preferredFont(forTextStyle: .body)
        view.adjustsFontForContentSizeCategory = true
        view.textColor = UIColor(Theme.Colors.primaryText)
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        view.text = text
    }
}

struct TypingIndicator: View {
    @EnvironmentObject var lang: LanguageManager
    /// What she is doing, shown beside the dots while a tool runs.
    var activity = ""
    /// A long wait: after a few seconds her short lines take the dots' place.
    @State private var long = false

    var body: some View {
        HStack(alignment: .bottom, spacing: Theme.Spacing.sm) {
            SandyAvatar(size: ChatMetrics.avatar, mood: .happy)
            HStack(spacing: 5) {
                if !activity.isEmpty {
                    LoadingDots()
                    Text(activity)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .padding(.leading, 4)
                        .transition(.opacity)
                        .accessibilityAddTraits(.updatesFrequently)
                } else if long {
                    SandyWaiting(compact: true, showsFace: false)
                } else {
                    LoadingDots()
                }
            }
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: activity)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: long)
            .padding(.vertical, Theme.Spacing.md)
            .padding(.horizontal, Theme.Spacing.md)
            .cardSurface(cornerRadius: Theme.Radius.bubble)
            Spacer(minLength: ChatMetrics.bubbleGutter)
        }
        .task {
            try? await Task.sleep(for: .seconds(3))
            long = true
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("chat.typingA11y"))
    }
}
