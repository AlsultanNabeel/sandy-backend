import SwiftUI
import PhotosUI

// Goes through the shared client so a 401 signs out like everywhere else.
extension APIClient {
    /// One page of the album, newest first, and the cursor for the page after it (nil at
    /// the end); pass that back as `before`.
    func photosList(album: String? = nil,
                    before: String? = nil) async throws -> (photos: [AlbumPhoto], next: String?) {
        var params: [String] = []
        if let album, !album.isEmpty { params.append("album=\(URLEscape.query(album))") }
        if let before { params.append("before=\(URLEscape.query(before))") }
        let path = "/api/photos" + (params.isEmpty ? "" : "?" + params.joined(separator: "&"))
        let r = try await request(path)
        let photos = (r["items"] as? [[String: Any]] ?? []).map { AlbumPhoto(server: $0) }
        return (photos, r["next"] as? String)
    }

    func photosAlbums() async throws -> [PhotoAlbum] {
        let r = try await request("/api/photos/albums")
        return (r["items"] as? [[String: Any]] ?? []).compactMap {
            guard let name = $0["name"] as? String, !name.isEmpty else { return nil }
            return PhotoAlbum(name: name, count: ($0["count"] as? NSNumber)?.intValue ?? 0)
        }
    }

    /// The photo as saved (nil from a server that does not send it back).
    @discardableResult
    func photosAdd(image: Data, name: String, album: String) async throws -> AlbumPhoto? {
        var body: [String: Any] = ["image": image.base64EncodedString()]
        if !name.isEmpty { body["name"] = name }
        if !album.isEmpty { body["album"] = album }
        // Default budget: `timeoutInterval` bounds idle time, not transfer length.
        let r = try await request("/api/photos", method: "POST", body: body)
        return (r["item"] as? [String: Any]).map { AlbumPhoto(server: $0) }
    }

    /// Renames a photo or moves it to another album (empty for none); nil leaves that one.
    func photosChange(id: String, name: String? = nil, album: String? = nil) async throws -> AlbumPhoto {
        var body: [String: Any] = [:]
        if let name { body["name"] = name }
        if let album { body["album"] = album }
        let r = try await request("/api/photos/\(URLEscape.segment(id))", method: "PATCH", body: body)
        guard let item = r["item"] as? [String: Any] else { throw APIError(message: "") }
        return AlbumPhoto(server: item)
    }

    func photosDelete(id: String) async throws {
        _ = try await request("/api/photos/\(URLEscape.segment(id))", method: "DELETE")
    }

    /// Raw image bytes. 30 s (not 15) because the album is often opened on a weak signal.
    func photosFile(id: String) async throws -> Data {
        try await rawGet("/api/photos/\(URLEscape.segment(id))/file", timeout: 30)
    }
}
