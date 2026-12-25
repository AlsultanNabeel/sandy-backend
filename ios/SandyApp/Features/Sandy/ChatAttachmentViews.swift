import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

// MARK: - In the thread

/// An attachment's picture, or why there is none. The server deletes attachments thirty
/// days after they are saved, so an old chat gets `expired` (404), not a placeholder for ever.
enum AttachmentImage: Equatable {
    case image(UIImage)
    case expired
    case failed
}

/// Bytes of attachments seen this session, so scrolling never fetches twice.
@MainActor
final class AttachmentImages {
    static let shared = AttachmentImages()
    private let cache = NSCache<NSString, UIImage>()
    /// What the bubbles draw; the whole picture is only for full screen.
    private let small = NSCache<NSString, UIImage>()
    /// The bubble's side in pixels, on a screen of three a point.
    static let bubblePixels: CGFloat = 660

    /// The picture as its bubble draws it.
    func bubble(_ id: String, _ image: UIImage) async -> UIImage {
        if let hit = small.object(forKey: id as NSString) { return hit }
        guard let made = await image.smallCopy(shortest: Self.bubblePixels) else { return image }
        small.setObject(made, forKey: id as NSString)
        return made
    }

    func load(_ id: String, api: APIClient) async -> AttachmentImage {
        if let hit = cache.object(forKey: id as NSString) { return .image(hit) }
        // Not on the server yet: his own, from the phone.
        if let own = WaitingPick.bytes(id, api).flatMap(UIImage.init(data:)) {
            cache.setObject(own, forKey: id as NSString)
            return .image(own)
        }
        let data: Data
        do {
            data = try await api.attachmentData(id: id)
        } catch let error as APIError where error.code == "not_found" {
            return .expired
        } catch {
            return .failed
        }
        guard let image = UIImage(data: data) else { return .failed }
        cache.setObject(image, forKey: id as NSString)
        return .image(image)
    }

    /// A pick went up and the server named it: its picture is shown under the new id at once.
    func renamed(_ old: String, to new: String) {
        for kept in [cache, small] {
            if let image = kept.object(forKey: old as NSString) { kept.setObject(image, forKey: new as NSString) }
        }
    }
}

/// A photo or a drawn image in a bubble; a tap opens it to zoom, save or share.
struct AttachmentPicture: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let attachment: ChatAttachment
    @State private var loaded: AttachmentImage?
    @State private var shown: UIImage?
    @State private var open = false

    private var image: UIImage? {
        if case .image(let image) = loaded { return image }
        return nil
    }

    var body: some View {
        Group {
            if let shown {
                Image(uiImage: shown).resizable().scaledToFill()
            } else if loaded == .expired {
                VStack(spacing: Theme.Spacing.sm) {
                    Image(systemName: "clock.badge.xmark").scaledFont(28)
                    Text(lang.s("chat.photoExpired")).font(Theme.Typography.caption)
                        .multilineTextAlignment(.center)
                }
                .foregroundColor(Theme.Colors.secondaryText)
                .padding(Theme.Spacing.md)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Theme.Colors.surface)
            } else {
                SkeletonBlock()
            }
        }
        .frame(width: 220, height: 220)
        .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture { if image != nil { open = true } }
        .task(id: attachment.id) {
            let got = await AttachmentImages.shared.load(attachment.id, api: state.api)
            if case .image(let whole) = got {
                shown = await AttachmentImages.shared.bubble(attachment.id, whole)
            }
            loaded = got
        }
        .fullScreenCover(isPresented: $open) {
            if let image { ImageViewer(image: image).environmentObject(state).environmentObject(lang) }
        }
        .accessibilityElement()
        .accessibilityLabel(lang.s(loaded == .expired ? "chat.photoExpired" : "chat.photo"))
        .accessibilityHint(image == nil ? "" : lang.s("chat.photoHint"))
        .accessibilityAddTraits(.isImage)
    }
}

/// A document in a bubble: its icon and name. A tap fetches it (his own, or one Sandy made,
/// such as a table's CSV) and opens the share sheet to save or send it.
struct AttachmentFileChip: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let attachment: ChatAttachment
    @State private var file: SharedFile?
    @State private var loading = false
    @State private var notice: String?

    var body: some View {
        Button {
            Task { await open() }
        } label: {
            HStack(spacing: Theme.Spacing.xs) {
                Label(attachment.name, systemImage: "doc.text.fill").lineLimit(1)
                if loading { ProgressView().controlSize(.small) }
            }
            .font(Theme.Typography.callout)
            .foregroundColor(Theme.Colors.primaryText)
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .background(Capsule().fill(Theme.Colors.surface))
        }
        .buttonStyle(.plain)
        .disabled(loading)
        .accessibilityHint(lang.s("chat.fileHint"))
        .sheet(item: $file) { ShareSheet(items: [$0.url]) }
        .alert(notice ?? "", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button(lang.s("common.done"), role: .cancel) {}
        }
    }

    private func open() async {
        loading = true
        defer { loading = false }
        do {
            let data: Data
            if let own = WaitingPick.bytes(attachment.id, state.api) {
                data = own
            } else {
                data = try await state.api.attachmentData(id: attachment.id)
            }
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(attachment.id, isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let name = attachment.name.isEmpty ? "file" : attachment.name.replacingOccurrences(of: "/", with: "-")
            let url = folder.appendingPathComponent(name)
            try data.write(to: url, options: .atomic)
            file = SharedFile(url: url)
        } catch let error as APIError where error.code == "not_found" {
            notice = lang.s("chat.fileExpired")
        } catch {
            notice = lang.s("chat.fileFailed")
        }
    }
}

/// A file written for the share sheet.
struct SharedFile: Identifiable {
    let url: URL
    var id: URL { url }
}

/// The system share sheet for files already on the phone.
struct ShareSheet: UIViewControllerRepresentable {
    let items: [Any]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

/// Whether the picture shown is in his album, under the id it is saved as. A changed picture is
/// another photo with its own id: under the old one the server keeps the photo it already has.
struct AlbumKeep {
    let id = ClientID.make()
    private(set) var kept = false

    /// `sent` came back saved; the picture may have been changed meanwhile.
    mutating func saved(_ sent: String) {
        if sent == id { kept = true }
    }
}

/// Full screen: pinch to zoom, double-tap to fit; keep it in his album with Sandy (My Life's
/// photos), save it to the phone, share it, or have her change it by his words (what the
/// images screen did before search and pictures became requests in the chat).
struct ImageViewer: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @State var image: UIImage
    @State private var scale: CGFloat = 1
    @State private var lastScale: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var lastOffset: CGSize = .zero
    @State private var saved = false
    @State private var notSaved = false
    @State private var album = AlbumKeep()
    @State private var keeping = false
    @State private var editing = false
    @State private var words = ""
    @State private var working = false
    @State private var failed: String?
    @FocusState private var wordsFocused: Bool

    var body: some View {
        NavigationStack {
            Image(uiImage: image)
                .resizable()
                .scaledToFit()
                .scaleEffect(scale)
                .offset(offset)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color.black)
                .overlay { if working { SandyWaiting(compact: true) } }
                .gesture(MagnificationGesture()
                    .onChanged { scale = max(1, lastScale * $0) }
                    .onEnded { _ in lastScale = scale })
                .simultaneousGesture(DragGesture()
                    .onChanged { v in
                        guard scale > 1 else { return }
                        offset = CGSize(width: lastOffset.width + v.translation.width,
                                        height: lastOffset.height + v.translation.height)
                    }
                    .onEnded { _ in lastOffset = offset })
                .onTapGesture(count: 2) {
                    withAnimation(Animation.spring(response: 0.3).reduced) {
                        scale = scale > 1 ? 1 : 2.5
                        lastScale = scale
                        offset = .zero
                        lastOffset = .zero
                    }
                }
                .accessibilityLabel(lang.s("chat.photo"))
                .safeAreaInset(edge: .bottom) { bar }
                .safeAreaInset(edge: .top) {
                    if notSaved { SandyNotice(lang.s("photos.saveFailed"), kind: .gentleWarning).padding() }
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button { dismiss() } label: { Image(systemName: "xmark") }
                            .accessibilityLabel(lang.s("a11y.close"))
                    }
                    ToolbarItemGroup(placement: .primaryAction) {
                        Button {
                            Task {
                                saved = await PhotoSaver.save(image)
                                notSaved = !saved
                                if saved { Haptics.play(.success) }
                                Announce.say(lang.s(saved ? "chat.saved" : "photos.saveFailed"))
                            }
                        } label: {
                            Image(systemName: saved ? "checkmark" : "square.and.arrow.down")
                        }
                        .accessibilityLabel(lang.s(saved ? "chat.saved" : "chat.save"))
                        ShareLink(item: Image(uiImage: image),
                                  preview: SharePreview(lang.s("chat.photo"), image: Image(uiImage: image))) {
                            Image(systemName: "square.and.arrow.up")
                        }
                        .accessibilityLabel(lang.s("chat.share"))
                    }
                }
                .toolbarBackground(.visible, for: .navigationBar)
        }
        .tint(Theme.Colors.onFill)
    }

    /// Under the picture: keep it in his album, or tell her what to change in it.
    private var bar: some View {
        VStack(spacing: Theme.Spacing.sm) {
            if let failed {
                Text(failed)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
            }
            if editing {
                HStack(spacing: Theme.Spacing.sm) {
                    TextField(lang.s("chat.editImagePrompt"), text: $words, axis: .vertical)
                        .lineLimit(1...3)
                        .focused($wordsFocused)
                        .submitLabel(.send)
                        .onSubmit(edit)
                        .foregroundColor(Theme.Colors.onFill)
                        .padding(.horizontal, Theme.Spacing.md)
                        .frame(minHeight: 44)
                        .background(Capsule().fill(Color.white.opacity(0.14)))
                    Button(action: edit) {
                        Image(systemName: "arrow.up.circle.fill")
                            .scaledFont(30)
                            .foregroundColor(Theme.Colors.accent)
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(PressScale())
                    .disabled(working || words.trimmingCharacters(in: .whitespaces).isEmpty)
                    .accessibilityLabel(lang.s("a11y.send"))
                }
            } else {
                HStack(spacing: Theme.Spacing.sm) {
                    viewerButton(album.kept ? "chat.keptInAlbum" : "chat.keepInAlbum",
                                 album.kept ? "checkmark" : "photo.stack", busy: keeping || album.kept) {
                        Task { await keep() }
                    }
                    viewerButton("chat.editImage", "wand.and.stars", busy: working) {
                        withAnimation(Animation.spring(response: 0.35,
                                                       dampingFraction: 0.85).reduced) { editing = true }
                        wordsFocused = true
                    }
                }
            }
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .padding(.bottom, Theme.Spacing.sm)
    }

    private func viewerButton(_ key: String, _ icon: String, busy: Bool,
                              action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(lang.s(key), systemImage: icon)
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.onFill)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Color.white.opacity(0.14)))
        }
        .buttonStyle(PressScale())
        .disabled(busy)
    }

    /// Into his album with Sandy (the photos in My Life).
    private func keep() async {
        guard let data = image.jpegData(compressionQuality: 0.9) else { return }
        keeping = true
        defer { keeping = false }
        failed = nil
        let id = album.id
        do {
            // Tapped again after a lost answer it is the same photo.
            try await state.api.photosAdd(id: id, image: data, name: "", album: "")
            album.saved(id)
            Haptics.play(.success)
            Announce.say(lang.s("chat.keptInAlbum"))
        } catch {
            failed = lang.s("chat.keepFailed")
        }
    }

    private func edit() {
        let prompt = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !prompt.isEmpty, !working, let data = image.jpegData(compressionQuality: 0.9) else { return }
        wordsFocused = false
        working = true
        failed = nil
        Task {
            defer { working = false }
            do {
                let out = try await state.api.editImage(image: data, prompt: prompt)
                guard let changed = UIImage(data: out) else { throw APIError(message: "") }
                withAnimation(Animation.easeInOut(duration: 0.3).reduced) {
                    image = changed
                    editing = false
                    words = ""
                    saved = false
                    album = AlbumKeep()
                    scale = 1
                    lastScale = 1
                    offset = .zero
                    lastOffset = .zero
                }
                Haptics.play(.success)
            } catch {
                failed = L10nErrors.s("imageEditFailed")
            }
        }
    }
}
