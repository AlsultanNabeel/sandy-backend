import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

// Chat attachments: what is picked waits above the field (with its upload progress and
// an ✕), goes up at once, and is sent with the next message. In the thread, photos and
// the images Sandy draws show inside their bubble; a tap opens them full screen.

// MARK: - Picking and uploading

@MainActor
final class AttachmentComposer: ObservableObject {
    struct Pending: Identifiable {
        let id = UUID()
        let name: String
        let isImage: Bool
        let preview: UIImage?
        var progress: Double = 0
        var uploaded: ChatAttachment?
        var error: String?
        /// Its bytes, once it found no internet: it can be sent, and goes up when there is one.
        var waiting: WaitingPick.Bytes?
    }

    @Published private(set) var items: [Pending] = []
    /// What was picked and did not get in, said over the field: past the four a message takes, or
    /// a picture that could not be read.
    @Published private(set) var notice = ""
    private var uploads: [UUID: Task<Void, Never>] = [:]

    /// Uploaded and ready to go with the message.
    var ready: [ChatAttachment] { items.compactMap(\.uploaded) }
    /// Still going up, or refused (too big): the send waits until it is up or taken away, so a
    /// message never goes without what he picked for it, in silence. One that only found no
    /// internet holds nothing: it goes with the message, when there is one.
    var holdsSend: Bool { items.contains { $0.uploaded == nil && $0.waiting == nil } }

    /// What goes with the message, in the order picked: each as the server has it, or as it will
    /// show until it is up.
    var outgoing: [ChatAttachment] {
        items.compactMap { item in item.uploaded ?? item.waiting.map { $0.pick.shown } }
    }

    /// Those of `outgoing` still to go up, their bytes kept on the phone from here on.
    func keepWaiting(_ api: APIClient) -> [WaitingPick] {
        items.compactMap { item in
            guard item.uploaded == nil, let waiting = item.waiting else { return nil }
            waiting.pick.keep(waiting.data, api)
            return waiting.pick
        }
    }
    var isFull: Bool { items.count >= Self.maxItems }

    /// Room for one more; with none, says so.
    private func hasRoom() -> Bool {
        if isFull { say("chat.attachFull") } else { notice = "" }
        return !isFull
    }

    private func say(_ key: String) {
        notice = LanguageManager.shared.s(key)
        Announce.say(notice)
    }

    static let maxItems = 4
    /// Longest side of a photo sent to Sandy, in pixels: plenty to see, a fraction of the bytes.
    nonisolated static let maxSide: CGFloat = 1600

    /// A photo from the library, made small from its file bytes, off the main thread.
    func addPhoto(_ data: Data, api: APIClient) {
        guard hasRoom() else { return }
        Task {
            let jpeg = await Task.detached(priority: .userInitiated) { Self.jpeg(from: data) }.value
            if let jpeg { add(jpeg, api: api) } else { say("chat.fileUnreadable") }
        }
    }

    /// A photo from the camera, made small off the main thread.
    func addImage(_ image: UIImage, api: APIClient) {
        guard hasRoom() else { return }
        Task {
            let jpeg = await Task.detached(priority: .userInitiated) { Self.jpeg(image) }.value
            if let jpeg { add(jpeg, api: api) }
        }
    }

    private func add(_ jpeg: Data, api: APIClient) {
        guard hasRoom() else { return }
        start(Pending(name: "photo.jpg", isImage: true, preview: UIImage(data: jpeg)),
              data: jpeg, mime: "image/jpeg", api: api)
    }

    func addFile(at url: URL, api: APIClient) {
        guard hasRoom() else { return }
        let type = UTType(filenameExtension: url.pathExtension)
        // A picture goes as one, made small like those from the library.
        if type?.conforms(to: .image) == true {
            Task {
                let data = await Task.detached(priority: .userInitiated) { Self.bytes(of: url) }.value
                if let data { addPhoto(data, api: api) } else { say("chat.fileUnreadable") }
            }
            return
        }
        let mime = type?.preferredMIMEType ?? "application/octet-stream"
        let item = Pending(name: url.lastPathComponent, isImage: false, preview: nil)
        items.append(item)
        // Off the main thread: a big file, or one iCloud has yet to bring down, takes its time.
        uploads[item.id] = Task {
            let data = await Task.detached(priority: .userInitiated) { Self.bytes(of: url) }.value
            guard !Task.isCancelled else { return }
            if let data {
                upload(item, data: data, mime: mime, api: api)
            } else {
                let line = LanguageManager.shared.s("chat.fileUnreadable")
                update(item.id) { $0.error = line }
                Announce.say(line)
            }
        }
    }

    nonisolated private static func bytes(of url: URL) -> Data? {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        return try? Data(contentsOf: url)
    }

    private func start(_ item: Pending, data: Data, mime: String, api: APIClient) {
        items.append(item)
        upload(item, data: data, mime: mime, api: api)
    }

    private func upload(_ item: Pending, data: Data, mime: String, api: APIClient) {
        let id = item.id
        uploads[id] = Task { @MainActor [weak self] in
            do {
                let saved = try await api.uploadAttachment(data, id: id.uuidString, name: item.name,
                                                           mime: mime) { share in
                    Task { @MainActor in self?.update(id) { $0.progress = share } }
                }
                self?.update(id) { $0.uploaded = saved; $0.progress = 1 }
            } catch {
                guard !error.isCancellation else { return }
                // The server's reason when it refused; with no line, it waits for one.
                let offline = LoadableStore.isConnectionError(error)
                let line = offline ? LanguageManager.shared.s("chat.pickWaits")
                    : (error as? APIError)?.message ?? LanguageManager.shared.s("chat.uploadFailed")
                let pick = WaitingPick(id: id.uuidString, name: item.name, mime: mime, isImage: item.isImage)
                self?.update(id) {
                    $0.error = line
                    if offline { $0.waiting = WaitingPick.Bytes(pick: pick, data: data) }
                }
                Announce.say(line)
            }
        }
    }

    private func update(_ id: UUID, _ change: (inout Pending) -> Void) {
        guard let idx = items.firstIndex(where: { $0.id == id }) else { return }
        change(&items[idx])
    }

    func remove(_ id: UUID) {
        notice = ""
        uploads.removeValue(forKey: id)?.cancel()
        items.removeAll { $0.id == id }
    }

    /// After sending: the field starts empty again.
    func clear() {
        uploads.values.forEach { $0.cancel() }
        uploads = [:]
        items = []
        notice = ""
    }

    /// At most `maxSide` pixels on the long side, decoding only what that size needs.
    nonisolated static func jpeg(from data: Data) -> Data? {
        ImageDownscale.jpeg(from: data, maxPixel: Int(maxSide), quality: 0.8)
    }

    /// At most `maxSide` pixels on the long side. Drawn at one pixel a point: the renderer's
    /// default is the screen's scale, which made a «1600» photo 4800 wide, bigger than it came.
    nonisolated static func jpeg(_ image: UIImage) -> Data? {
        let pixels = CGSize(width: image.size.width * image.scale, height: image.size.height * image.scale)
        let side = max(pixels.width, pixels.height)
        guard side > maxSide else { return image.jpegData(compressionQuality: 0.8) }
        let size = CGSize(width: (pixels.width * maxSide / side).rounded(),
                          height: (pixels.height * maxSide / side).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let small = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: size))
        }
        return small.jpegData(compressionQuality: 0.8)
    }
}

/// The plus at the field's start: photos, the camera, or a document.
struct AttachButton: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var composer: AttachmentComposer
    @State private var photos: [PhotosPickerItem] = []
    @State private var showPhotos = false
    @State private var showCamera = false
    @State private var showFiles = false

    static let fileTypes: [UTType] = [.image, .pdf, .plainText, .commaSeparatedText, .json, .html,
                                      UTType("net.daringfireball.markdown") ?? .plainText,
                                      UTType("org.openxmlformats.wordprocessingml.document") ?? .data]

    var body: some View {
        Menu {
            Button { showPhotos = true } label: { Label(lang.s("chat.attachPhotos"),
                                                        systemImage: "photo.on.rectangle") }
            if UIImagePickerController.isSourceTypeAvailable(.camera) {
                Button { showCamera = true } label: { Label(lang.s("chat.attachCamera"), systemImage: "camera") }
            }
            Button { showFiles = true } label: { Label(lang.s("chat.attachFiles"), systemImage: "doc") }
        } label: {
            Image(systemName: "plus")
                .symbol(Theme.Icon.md)
                .foregroundColor(composer.isFull ? Theme.Colors.quiet : Theme.Colors.ice)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .disabled(composer.isFull)
        .accessibilityLabel(lang.s("chat.attach"))
        .photosPicker(isPresented: $showPhotos, selection: $photos,
                      maxSelectionCount: AttachmentComposer.maxItems - composer.items.count, matching: .images)
        .onChange(of: photos) { _, picked in
            photos = []
            for item in picked {
                Task {
                    if let data = try? await item.loadTransferable(type: Data.self) {
                        composer.addPhoto(data, api: state.api)
                    }
                }
            }
        }
        .fullScreenCover(isPresented: $showCamera) {
            CameraPicker { image in composer.addImage(image, api: state.api) }
                .ignoresSafeArea()
        }
        .fileImporter(isPresented: $showFiles, allowedContentTypes: Self.fileTypes,
                      allowsMultipleSelection: true) { result in
            for url in (try? result.get()) ?? [] { composer.addFile(at: url, api: state.api) }
        }
    }
}

/// The system camera, for one photo.
private struct CameraPicker: UIViewControllerRepresentable {
    let picked: (UIImage) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let parent: CameraPicker
        init(_ parent: CameraPicker) { self.parent = parent }

        func imagePickerController(_ picker: UIImagePickerController,
                                   didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage { parent.picked(image) }
            parent.dismiss()
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { parent.dismiss() }
    }
}

/// What waits above the field: a thumbnail or a file chip each, with progress and ✕.
struct AttachmentStrip: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var composer: AttachmentComposer

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(composer.items) { item in tile(item) }
            }
            .padding(.top, 6)
        }
    }

    private func tile(_ item: AttachmentComposer.Pending) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ZStack {
                if let preview = item.preview {
                    Image(uiImage: preview).resizable().scaledToFill()
                } else {
                    VStack(spacing: 4) {
                        Image(systemName: "doc.text").symbol(Theme.Icon.lg)
                            .foregroundColor(Theme.Colors.ice)
                        Text(item.name).font(Theme.Typography.quiet).lineLimit(2)
                            .foregroundColor(Theme.Colors.text)
                    }
                    .padding(Theme.Spacing.xs)
                }
                if item.uploaded == nil && item.error == nil {
                    Theme.Colors.home.opacity(0.5)
                    ProgressView(value: item.progress)
                        .progressViewStyle(.circular)
                        .tint(Theme.Colors.eye)
                }
            }
            .frame(width: 72, height: 72)
            .background(Theme.Colors.surface2)
            .clipShape(RoundedRectangle(cornerRadius: Theme.Corner.small, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.Corner.small, style: .continuous)
                .stroke(item.error == nil ? Theme.Colors.line : Theme.Colors.warning, lineWidth: 1))
            .overlay(alignment: .topTrailing) {
                Button { composer.remove(item.id) } label: {
                    Image(systemName: "xmark")
                        .symbol(11)
                        .foregroundColor(Theme.Colors.eye)
                        .frame(width: 22, height: 22)
                        .background(Circle().fill(Theme.Colors.deep))
                        .frame(width: 44, height: 44, alignment: .topTrailing)
                        .contentShape(Rectangle())
                }
                .offset(x: 6, y: -6)
                .accessibilityLabel(lang.s("chat.removeAttachment"))
            }
            if let error = item.error {
                Text(error).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.warning)
                    .frame(width: 140, alignment: .leading).fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(item.isImage ? lang.s("chat.photo") : item.name)
        .accessibilityValue(item.error ?? (item.uploaded == nil ? lang.s("chat.uploading") : ""))
    }
}
