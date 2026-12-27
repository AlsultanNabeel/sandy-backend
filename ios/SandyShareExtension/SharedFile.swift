import Foundation
import UniformTypeIdentifiers

/// A document shared from another app (a PDF, a Word file, a text file), as the chat's own
/// attachments go: the server reads it and says so when it is a kind it cannot.
struct SharedFile {
    let name: String
    let mime: String
    let data: Data

    /// The most the server takes for a document (`attachments.MAX_FILE_BYTES`).
    static let maxBytes = 5 * 1024 * 1024

    static func load(_ provider: NSItemProvider) async throws -> SharedFile? {
        let word = UTType("org.openxmlformats.wordprocessingml.document")
        for type in [UTType.fileURL, UTType.pdf, word].compactMap({ $0 })
        where provider.hasItemConformingToTypeIdentifier(type.identifier) {
            let value = await item(provider, type)
            if let url = value as? URL, url.isFileURL { return try read(url) }
            if let data = value as? Data {
                // A file's address can come as bytes.
                if type == .fileURL {
                    guard let url = URL(dataRepresentation: data, relativeTo: nil), url.isFileURL else { continue }
                    return try read(url)
                }
                guard data.count <= maxBytes else { throw ShareError.fileTooBig }
                return SharedFile(name: provider.suggestedName ?? "file", mime: mime(type), data: data)
            }
        }
        return nil
    }

    private static func read(_ url: URL) throws -> SharedFile {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        // Its size first: the extension has little memory.
        if let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize, size > maxBytes {
            throw ShareError.fileTooBig
        }
        guard let data = try? Data(contentsOf: url) else { throw ShareError.fileUnreadable }
        return SharedFile(name: url.lastPathComponent, mime: mime(UTType(filenameExtension: url.pathExtension)),
                          data: data)
    }

    private static func mime(_ type: UTType?) -> String {
        type?.preferredMIMEType ?? "application/octet-stream"
    }

    private static func item(_ provider: NSItemProvider, _ type: UTType) async -> Any? {
        await withCheckedContinuation { (cont: CheckedContinuation<Any?, Never>) in
            provider.loadItem(forTypeIdentifier: type.identifier, options: nil) { value, _ in
                cont.resume(returning: value)
            }
        }
    }
}
