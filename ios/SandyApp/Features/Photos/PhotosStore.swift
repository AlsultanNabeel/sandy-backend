import SwiftUI
import PhotosUI

/// What the album screen shows, kept on disk for opening offline.
private struct PhotosCopy: Codable {
    let photos: [AlbumPhoto]
    let albums: [PhotoAlbum]
}

@MainActor
final class PhotosStore: LoadableStore {
    @Published var photos: [AlbumPhoto] = []
    @Published var albums: [PhotoAlbum] = []
    @Published var selectedAlbum: String?   // nil = الكل
    /// The cursor for the album's next page; nil once the last one is here.
    @Published private(set) var nextPage: String?
    private var loadingMore = false

    var hasMore: Bool { nextPage != nil }

    private var loadTask: Task<Void, Never>?

    /// يجلب الصور (مصفّاة بالألبوم المختار) + قائمة الألبومات بالتوازي.
    func load(api: APIClient) async {
        loadTask?.cancel()
        let album = selectedAlbum
        let key = "photos.\(album ?? "all")"
        if album == nil {
            restoreSnapshot(PhotosCopy.self, key: key, api: api) { photos = $0.photos; albums = $0.albums }
        }
        let gen = beginLoad()
        let task = Task { @MainActor in
            defer { endLoad(gen) }
            do {
                async let photosRes = api.photosList(album: album)
                async let albumsRes = api.photosAlbums()
                let (p, next) = try await photosRes
                let a = try await albumsRes
                guard isCurrentLoad(gen) else { return }
                photos = p
                nextPage = next
                albums = a
                markLoaded()
                saveSnapshot(PhotosCopy(photos: p, albums: a), key: key, api: api)
            } catch {
                failLoad(error, generation: gen) { notify("photos.errorLoad") }
            }
        }
        loadTask = task
        await task.value
    }

    /// The page after the ones shown (the grid asks as it reaches its end).
    func loadMore(api: APIClient) async {
        guard let cursor = nextPage, !loadingMore else { return }
        loadingMore = true
        defer { loadingMore = false }
        let album = selectedAlbum
        do {
            let (more, next) = try await api.photosList(album: album, before: cursor)
            guard album == selectedAlbum, cursor == nextPage else { return }
            let seen = Set(photos.map(\.id))
            photos += more.filter { !seen.contains($0.id) }
            nextPage = next
        } catch {
            notify("photos.errorLoad")
        }
    }

    /// تصفية الألبوم تُعيد الجلب من الباك-إند (الوسم فلتر على الخادم).
    func select(album: String?, api: APIClient) {
        let next = (selectedAlbum == album) ? nil : album
        guard next != selectedAlbum else { return }
        selectedAlbum = next
        Task { await load(api: api) }
    }

    /// تصفية نصّية محلّية فوق المُحمَّل (وصف/اسم/وسوم) — بحث فوري بلا نداء.
    func visiblePhotos(matching query: String) -> [AlbumPhoto] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return photos }
        return photos.filter { p in
            let hay = ([p.name, p.caption] + p.tags).joined(separator: " ").lowercased()
            return hay.contains(q)
        }
    }

    /// A photo is sent at most this many pixels on its long side (the server takes 8 MB).
    static let uploadMaxPixel = 2048

    /// The photo just added, for the album to open once the add sheet has closed.
    @Published var justAdded: AlbumPhoto?

    /// إضافة صورة (JPEG مصغّرة) ثم إعادة جلب. nil when it saved; else the line the add sheet
    /// shows (the album's own notice is under the sheet, out of sight). The new photo is first
    /// in the grid, in a filter that shows it, and waits in `justAdded` to be opened.
    func add(api: APIClient, jpeg: Data, name: String, album: String) async -> String? {
        do {
            let added = try await api.photosAdd(image: jpeg, name: name, album: album)
            clearNotice()
            if let shown = selectedAlbum, shown != album { selectedAlbum = nil }
            await load(api: api)
            if let added {
                photos.removeAll { $0.id == added.id }
                photos.insert(added, at: 0)
                justAdded = added
            }
            return nil
        } catch let error as APIError where error.kind == .server && error.code != nil {
            return error.message
        } catch {
            return LanguageManager.shared.s("photos.errorAdd")
        }
    }

    /// Renames a photo or moves it to another album (nil leaves that one as it is). nil when
    /// it saved; else the line the edit sheet shows. The album counts are read again after a move.
    func change(api: APIClient, photo: AlbumPhoto, name: String?, album: String?) async -> String? {
        do {
            let changed = try await api.photosChange(id: photo.id, name: name, album: album)
            if let i = photos.firstIndex(where: { $0.id == photo.id }) { photos[i] = changed }
            if album != nil, let fresh = try? await api.photosAlbums() { albums = fresh }
            return nil
        } catch let error as APIError where error.kind == .server && error.code != nil {
            return error.message
        } catch {
            return LanguageManager.shared.s("photos.errorChange")
        }
    }

    /// حذف متفائل فوري ثم مصالحة مع الباك-إند عند الفشل.
    func delete(api: APIClient, photo: AlbumPhoto) {
        guard let idx = photos.firstIndex(where: { $0.id == photo.id }) else { return }
        optimistic(
            "photos.errorDelete",
            apply: { self.photos.remove(at: idx) },
            rollback: { self.photos.insert(photo, at: min(idx, self.photos.count)) },
            call: { try await api.photosDelete(id: photo.id) }
        )
    }
}
