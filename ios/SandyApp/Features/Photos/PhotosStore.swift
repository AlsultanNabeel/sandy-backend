import SwiftUI
import PhotosUI

/// What the album screen shows, kept on disk for opening offline.
private struct PhotosCopy: Codable {
    let photos: [AlbumPhoto]
    let albums: [PhotoAlbum]
    /// nil in a copy kept before groups.
    let groups: [PhotoGroup]?
}

@MainActor
final class PhotosStore: LoadableStore {
    @Published var photos: [AlbumPhoto] = []
    @Published var albums: [PhotoAlbum] = []
    @Published var selectedAlbum: String?   // nil = الكل
    @Published var groups: [PhotoGroup] = []
    /// The group the grid shows (its id); an album and a group are not picked together.
    @Published var selectedGroup: String?
    /// The cursor for the album's next page; nil once the last one is here.
    @Published private(set) var nextPage: String?
    @Published private(set) var moreFailed = false
    private var loadingMore = false

    var hasMore: Bool { nextPage != nil }

    private var loadTask: Task<Void, Never>?

    /// يجلب الصور (مصفّاة بالألبوم المختار) + قائمة الألبومات بالتوازي.
    func load(api: APIClient) async {
        loadTask?.cancel()
        let album = selectedAlbum
        let group = selectedGroup
        let key = "photos.\(album ?? "all")"
        if album == nil && group == nil {
            restoreSnapshot(PhotosCopy.self, key: key, api: api) {
                photos = $0.photos
                albums = $0.albums
                groups = $0.groups ?? groups
            }
        }
        let gen = beginLoad()
        let edits = localEdits
        let task = Task { @MainActor in
            defer { endLoad(gen) }
            do {
                async let photosRes = api.photosList(album: album, group: group)
                async let albumsRes = api.photosAlbums()
                // A server from before groups has no such route: the album still opens.
                async let groupsRes = try? api.photosGroups()
                let (p, next) = try await photosRes
                let a = try await albumsRes
                let g = await groupsRes
                // A list read before a photo was deleted here would bring it back.
                guard isCurrentLoad(gen), edits == localEdits else { return }
                photos = p
                nextPage = next
                albums = a
                if let g { groups = g }
                markLoaded()
                if album == nil && group == nil {
                    saveSnapshot(PhotosCopy(photos: p, albums: a, groups: g ?? groups), key: key, api: api)
                }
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
        moreFailed = false
        defer { loadingMore = false }
        let album = selectedAlbum
        let group = selectedGroup
        let edits = localEdits
        do {
            let (more, next) = try await api.photosList(album: album, group: group, before: cursor)
            guard album == selectedAlbum, group == selectedGroup, cursor == nextPage,
                  edits == localEdits else { return }
            let seen = Set(photos.map(\.id))
            photos += more.filter { !seen.contains($0.id) }
            nextPage = next
        } catch {
            guard !error.isCancellation else { return }
            moreFailed = true
            notify("photos.errorLoad")
        }
    }

    /// تصفية الألبوم تُعيد الجلب من الباك-إند (الوسم فلتر على الخادم).
    func select(album: String?, api: APIClient) {
        let next = (selectedAlbum == album) ? nil : album
        guard next != selectedAlbum || selectedGroup != nil else { return }
        selectedAlbum = next
        selectedGroup = nil
        clearGrid()
        Task { await load(api: api) }
    }

    /// Shows one group's photos (again to show them all).
    func select(group: String?, api: APIClient) {
        selectedGroup = (selectedGroup == group) ? nil : group
        selectedAlbum = nil
        clearGrid()
        Task { await load(api: api) }
    }

    /// Another filter: the photos of the one before never stand under it.
    private func clearGrid() {
        photos = []
        nextPage = nil
        hasSnapshot = false
        offline = false
    }

    /// The group the grid shows, if one is picked.
    var shownGroup: PhotoGroup? { groups.first { $0.id == selectedGroup } }

    /// The titles of the groups a photo is in.
    func groupTitles(of photo: AlbumPhoto) -> [String] {
        photo.groups.compactMap { id in groups.first { $0.id == id }?.title }
    }

    /// Makes a group (no `id`) or changes one: its words, and photos in and out. nil when it
    /// saved; else the line the group sheet shows. The grid is read again, so each photo
    /// knows its groups.
    func saveGroup(api: APIClient, id: String?, fields: PhotoGroupFields,
                   add: [String], remove: [String]) async -> String? {
        do {
            let saved: PhotoGroup
            if let id {
                saved = try await api.photosGroupChange(id: id, fields, add: add, remove: remove)
            } else {
                saved = try await api.photosGroupAdd(fields, photoIDs: add)
            }
            groups.removeAll { $0.id == saved.id }
            groups.insert(saved, at: 0)
            await load(api: api)
            return nil
        } catch let error as APIError where error.kind == .server && error.code != nil {
            return error.message
        } catch {
            return LanguageManager.shared.s("photos.errorGroup")
        }
    }

    /// The group goes at once (its photos stay); back again if the server says no.
    func deleteGroup(api: APIClient, group: PhotoGroup) {
        guard let idx = groups.firstIndex(where: { $0.id == group.id }) else { return }
        if selectedGroup == group.id { selectedGroup = nil }
        optimistic(
            "photos.errorGroupDelete",
            apply: { self.groups.remove(at: idx) },
            rollback: { self.groups.insert(group, at: min(idx, self.groups.count)) },
            call: {
                try await api.photosGroupDelete(id: group.id)
                await self.load(api: api)
            }
        )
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
    func add(api: APIClient, jpeg: Data, name: String, album: String,
             id: String = ClientID.make()) async -> String? {
        do {
            let added = try await api.photosAdd(id: id, image: jpeg, name: name, album: album)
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
            apply: { self.photos.remove(at: idx); self.noteEdit() },
            rollback: { self.photos.insert(photo, at: min(idx, self.photos.count)) },
            call: {
                try await api.photosDelete(id: photo.id)
                PhotoThumb.forget(photo.id, userId: api.currentUserId)
            }
        )
    }
}
