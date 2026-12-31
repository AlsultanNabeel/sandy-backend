import SwiftUI
import UIKit
import ImageIO
import UniformTypeIdentifiers

// «شارك مع ساندي» من أي تطبيق: رابط، نص، صورة وحدة، أو ملف واحد. الأفعال:
//  • لخّصلي     → نص/رابط: POST /api/agent · صورة: POST /api/analyze-image · ملف: /api/attachments وبعدها /api/agent
//  • احفظه      → نص: /api/memory · رابط: /api/share/saved + /api/memory · صورة: /api/photos
//  • حوّله لمهمة → POST /api/tasks (الصورة بتنوصف أول بسطر قصير، والملف باسمه)

final class ShareViewController: UIViewController {
    private var model: ShareModel?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(Theme.Colors.surface1)

        let model = ShareModel(context: extensionContext)
        self.model = model
        let host = UIHostingController(rootView: ShareSheetView(model: model))
        host.view.backgroundColor = .clear
        host.view.translatesAutoresizingMaskIntoConstraints = false
        addChild(host)
        view.addSubview(host.view)
        NSLayoutConstraint.activate([
            host.view.topAnchor.constraint(equalTo: view.topAnchor),
            host.view.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            host.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            host.view.trailingAnchor.constraint(equalTo: view.trailingAnchor),
        ])
        host.didMove(toParent: self)

        Task { await model.loadInput() }
    }
}


enum ShareAction: CaseIterable {
    case summarize, save, task
}

@MainActor
final class ShareModel: ObservableObject {
    @Published var text: String?
    @Published var url: URL?
    @Published var imageData: Data?
    @Published var file: SharedFile?
    /// The file's id on the server, once it got there.
    private var fileID: String?
    @Published var loadingInput = true
    @Published var busy: ShareAction?
    @Published var result: String?
    @Published var error: String?

    /// What was done from this share: its button is off, so it is not done again.
    @Published private(set) var done: Set<ShareAction> = []
    /// The id each action goes under: tried again after a lost answer, it is the same request.
    private let ids: [ShareAction: String] = Dictionary(uniqueKeysWithValues: ShareAction.allCases.map {
        ($0, UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
    })

    private weak var context: NSExtensionContext?

    init(context: NSExtensionContext?) {
        self.context = context
    }

    /// Keeping it is for a text, a link or a photo: a document has no place of its own to be kept in.
    var offered: [ShareAction] { file == nil ? ShareAction.allCases : [.summarize, .task] }

    var hasContent: Bool {
        imageData != nil || file != nil || url != nil || !(text ?? "").isEmpty
    }


    func loadInput() async {
        let items = (context?.inputItems as? [NSExtensionItem]) ?? []
        var foundText: String?
        var foundURL: URL?
        var foundImage: Data?
        var foundFile: SharedFile?
        for item in items {
            if foundText == nil, let t = item.attributedContentText?.string,
               !t.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                foundText = t
            }
            for provider in item.attachments ?? [] {
                if foundImage == nil, provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                    foundImage = await Self.loadImage(provider)
                    continue
                }
                if foundFile == nil, foundImage == nil {
                    do {
                        foundFile = try await SharedFile.load(provider)
                    } catch {
                        self.error = error.localizedDescription
                    }
                    if foundFile != nil { continue }
                }
                if foundURL == nil, provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                    if let u = await Self.loadURL(provider), !u.isFileURL { foundURL = u }
                } else if foundText == nil, provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    foundText = await Self.loadText(provider)
                }
            }
        }
        // بعض التطبيقات بتشارك الرابط كنص.
        if foundURL == nil, let t = foundText?.trimmingCharacters(in: .whitespacesAndNewlines),
           !t.contains(" "), let u = URL(string: t), let scheme = u.scheme?.lowercased(),
           scheme == "http" || scheme == "https" {
            foundURL = u
            foundText = nil
        }
        text = foundText
        url = foundURL
        imageData = foundImage
        file = foundFile
        loadingInput = false
    }

    private static func loadItem(_ provider: NSItemProvider, _ type: UTType) async -> Any? {
        await withCheckedContinuation { (cont: CheckedContinuation<Any?, Never>) in
            provider.loadItem(forTypeIdentifier: type.identifier, options: nil) { value, _ in
                cont.resume(returning: value)
            }
        }
    }

    private static func loadURL(_ provider: NSItemProvider) async -> URL? {
        let value = await loadItem(provider, .url)
        if let u = value as? URL { return u }
        if let s = value as? String { return URL(string: s) }
        if let d = value as? Data { return URL(dataRepresentation: d, relativeTo: nil) }
        return nil
    }

    private static func loadText(_ provider: NSItemProvider) async -> String? {
        let value = await loadItem(provider, .plainText)
        if let s = value as? String { return s }
        if let a = value as? NSAttributedString { return a.string }
        if let d = value as? Data { return String(data: d, encoding: .utf8) }
        return nil
    }

    /// JPEG مصغّرة: ذاكرة إضافات المشاركة محدودة (around 120 MB). A file or bytes are
    /// shrunk by ImageIO without a full decode (a 48 MP photo decoded whole is ~190 MB and
    /// got the extension killed); only a provider that hands over a UIImage is drawn.
    /// Same approach as the app's `ImageDownscale` (a separate target, so its own copy).
    private static func loadImage(_ provider: NSItemProvider) async -> Data? {
        let value = await loadItem(provider, .image)
        if let u = value as? URL {
            return CGImageSourceCreateWithURL(u as CFURL, nil).flatMap { smallJPEG($0) }
        }
        if let d = value as? Data {
            return CGImageSourceCreateWithData(d as CFData, nil).flatMap { smallJPEG($0) }
        }
        guard let image = value as? UIImage else { return nil }
        return downscaled(image, maxSide: maxSide).jpegData(compressionQuality: 0.8)
    }

    private static let maxSide: CGFloat = 1600

    private static func smallJPEG(_ source: CGImageSource) -> Data? {
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: Int(maxSide),
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        else { return nil }
        return UIImage(cgImage: image).jpegData(compressionQuality: 0.8)
    }

    private static func downscaled(_ image: UIImage, maxSide: CGFloat) -> UIImage {
        let side = max(image.size.width, image.size.height)
        guard side > maxSide else { return image }
        let scale = maxSide / side
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: size, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: size))
        }
    }


    private var contentLine: String {
        var parts: [String] = []
        if let t = text?.trimmingCharacters(in: .whitespacesAndNewlines), !t.isEmpty { parts.append(t) }
        if let u = url { parts.append(u.absoluteString) }
        return String(parts.joined(separator: "\n").prefix(6000))
    }

    func run(_ action: ShareAction) async {
        guard busy == nil, !done.contains(action) else { return }
        guard let api = ShareAPI.load() else {
            error = ShareError.signedOut.errorDescription
            return
        }
        busy = action
        error = nil
        result = nil
        defer { busy = nil }
        do {
            switch action {
            case .summarize: result = try await summarize(api)
            case .save: result = try await save(api)
            case .task: result = try await makeTask(api)
            }
            done.insert(action)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } catch {
            self.error = error.localizedDescription
            UINotificationFeedbackGenerator().notificationOccurred(.error)
        }
    }

    private func summarize(_ api: ShareAPI) async throws -> String {
        if let img = imageData {
            let res = try await api.post("/api/analyze-image", [
                "image": img.base64EncodedString(),
                "question": ShareText.t("لخّصلي شو في بهالصورة", "Summarize what's in this image"),
            ], timeout: 90)
            return (res["reply"] as? String) ?? ""
        }
        if let file {
            let id = try await uploaded(file, api)
            let res = try await api.post("/api/agent", [
                "message": ShareText.t("لخّصلي هالملف", "Summarize this file for me"),
                "attachments": [id], "client_msg_id": ids[.summarize] ?? "",
            ], timeout: 120)
            return (res["reply"] as? String) ?? ""
        }
        let prompt = ShareText.t("لخّصلي هاد: ", "Summarize this for me: ") + contentLine
        let res = try await api.post("/api/agent", ["message": prompt, "client_msg_id": ids[.summarize] ?? ""], timeout: 90)
        return (res["reply"] as? String) ?? ""
    }

    private func uploaded(_ file: SharedFile, _ api: ShareAPI) async throws -> String {
        if let fileID { return fileID }
        let res = try await api.post("/api/attachments", [
            "id": ids[.summarize] ?? "", "data": file.data.base64EncodedString(),
            "name": file.name, "mime": file.mime,
        ], timeout: 120)
        guard let id = (res["item"] as? [String: Any])?["id"] as? String else { throw ShareError.server(nil) }
        fileID = id
        return id
    }

    private func save(_ api: ShareAPI) async throws -> String {
        if let img = imageData {
            _ = try await api.post("/api/photos", [
                "image": img.base64EncodedString(),
                "name": text ?? "",
                "id": ids[.save] ?? "",
            ], timeout: 90)
            return ShareText.t("انحفظت الصورة بألبوم ساندي.", "Saved the photo to Sandy's album.")
        }
        // A note in the log (My life): Sandy finds it when asked, the user sees it there.
        let memo = ShareText.t("حفظت هاد: ", "Saved this: ") + contentLine
        _ = try await api.post("/api/entries", ["kind": "note", "text": String(memo.prefix(2000)),
                                                "id": ids[.save] ?? ""])
        return ShareText.t("انحفظ بسجلّك عند ساندي.", "Saved to your log in Sandy.")
    }

    private func makeTask(_ api: ShareAPI) async throws -> String {
        var title: String
        var note = ""
        if let img = imageData {
            let res = try await api.post("/api/analyze-image", [
                "image": img.base64EncodedString(),
                "question": ShareText.t(
                    "اكتب عنوان مهمة وحدة قصيرة (أقل من عشر كلمات) من هالصورة، بدون أي شرح",
                    "Write one short task title (under ten words) from this image, with no explanation"),
            ], timeout: 90)
            title = ((res["reply"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        } else if let file {
            title = ShareText.t("اقرأ: ", "Read: ") + file.name
        } else {
            let t = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let firstLine = t.split(separator: "\n").first.map(String.init) ?? ""
            if !firstLine.isEmpty {
                title = String(firstLine.prefix(120))
            } else if let u = url {
                title = ShareText.t("اقرأ: ", "Read: ") + (u.host ?? u.absoluteString)
            } else {
                title = ""
            }
            if let u = url { note = u.absoluteString }
            if t.count > title.count { note = note.isEmpty ? String(t.prefix(2000)) : note + "\n" + String(t.prefix(2000)) }
        }
        if title.isEmpty { title = ShareText.t("مهمة من المشاركة", "Task from share") }
        var body: [String: Any] = ["list": "tasks", "text": title, "id": ids[.task] ?? ""]
        if !note.isEmpty { body["data"] = ["notes": note] }
        _ = try await api.post("/api/items", body)
        return ShareText.t("ضفت المهمة: ", "Added task: ") + title
    }


    func close() {
        context?.completeRequest(returningItems: nil, completionHandler: nil)
    }
}


struct ShareSheetView: View {
    @ObservedObject var model: ShareModel

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            header
            if model.loadingInput {
                ProgressView().tint(Theme.Colors.ice).frame(maxWidth: .infinity)
            } else if !model.hasContent {
                Text(ShareText.t("ما لقيت شي أشاركه.", "Nothing to share here."))
                    .foregroundStyle(Theme.Colors.quiet)
            } else {
                preview
                actions
            }
            if let error = model.error {
                Text(error)
                    .font(Theme.Typography.quiet)
                    .foregroundStyle(Theme.Colors.warning)
            }
            if let result = model.result {
                ScrollView {
                    Text(result)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Spacer(minLength: 0)
        }
        .font(Theme.Typography.body)
        .foregroundStyle(Theme.Colors.text)
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Theme.Colors.surface1.ignoresSafeArea())
        .environment(\.layoutDirection, ShareText.isArabic ? .rightToLeft : .leftToRight)
        .preferredColorScheme(.dark)
    }

    private var header: some View {
        HStack(spacing: 12) {
            SandyMark(width: 36)
            Text(ShareText.t("شارك مع ساندي", "Share with Sandy"))
                .font(Theme.Typography.heading)
                .foregroundStyle(Theme.Colors.eye)
            Spacer()
            Button(ShareText.t("تم", "Done")) { model.close() }
                .font(Theme.Typography.label)
                .foregroundStyle(Theme.Colors.ice)
                .frame(minHeight: 44)
        }
    }

    private var preview: some View {
        HStack(spacing: 16) {
            if let data = model.imageData, let image = UIImage(data: data) {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFill()
                    .frame(width: 64, height: 64)
                    .clipShape(RoundedRectangle(cornerRadius: Theme.Corner.tile, style: .continuous))
            } else {
                Image(systemName: model.file != nil ? "doc.text" : model.url != nil ? "link" : "text.alignleft")
                    .font(.system(size: 20, weight: .medium))
                    .foregroundStyle(Theme.Colors.ice)
                    .frame(width: 56, height: 56)
                    .background(RoundedRectangle(cornerRadius: Theme.Corner.tile, style: .continuous)
                        .fill(Theme.Colors.surface2))
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 4) {
                if let file = model.file { Text(file.name).lineLimit(2) }
                if let t = model.text, !t.isEmpty { Text(t).lineLimit(3) }
                if let u = model.url {
                    Text(u.absoluteString).lineLimit(1)
                        .font(Theme.Typography.quiet)
                        .foregroundStyle(Theme.Colors.quiet)
                        .environment(\.layoutDirection, .leftToRight)
                }
            }
            Spacer(minLength: 0)
        }
    }

    private var actions: some View {
        VStack(spacing: 8) {
            actionButton(.summarize, title: ShareText.t("لخّصلي", "Summarize"))
            actionButton(.task, title: ShareText.t("حوّله لمهمة", "Make it a task"))
            if model.offered.contains(.save) {
                actionButton(.save, title: ShareText.t("احفظه", "Save it"))
            }
        }
    }

    private func actionButton(_ action: ShareAction, title: String) -> some View {
        Button {
            Task { await model.run(action) }
        } label: {
            HStack(spacing: 8) {
                if model.busy == action {
                    ProgressView().tint(Theme.Colors.eye)
                } else if model.done.contains(action) {
                    Image(systemName: "checkmark").font(.system(size: 15, weight: .semibold))
                }
                Text(title).font(Theme.Typography.strong)
            }
            .foregroundStyle(Theme.Colors.eye)
            .frame(maxWidth: .infinity, minHeight: 52)
            .background(RoundedRectangle(cornerRadius: Theme.Corner.round, style: .continuous)
                .fill(action == .summarize ? AnyShapeStyle(Theme.Colors.bodyFill)
                                           : AnyShapeStyle(Theme.Colors.surface2)))
        }
        .buttonStyle(.plain)
        .disabled(model.busy != nil || model.done.contains(action))
        .opacity(model.done.contains(action) ? 0.6 : 1)
    }
}
