import SwiftUI
import PhotosUI

/// شاشة الألبوم — صور المستخدم المحفوظة عند ساندي عبر `/api/photos`. كل صورة لها
/// وصف ووسوم ذكية (يولّدها الباك-إند بالخلفية)، والألبوم = وسم. البايتات تُجلب لكل
/// صورة من `/api/photos/<id>/file`. نمط الستور المعتمد: الجلب بمهمة يملكها الستور.
/// مفصولة تمامًا عن تيليجرام: الرفع base64 والعرض من GridFS عبر REST.
struct PhotosView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @StateObject private var store = PhotosStore()
    @State private var query = ""
    @State private var showAdd = false
    /// The photo open full screen, with the ones it swipes through.
    @State private var opened: OpenedPhoto?
    /// The photo he asked Sandy about from the viewer: the chat opens once it has closed.
    @State private var askAbout: AlbumPhoto?
    /// The group sheet, for a new group or one to change.
    @State private var groupSheet: GroupSheetOpen?
    /// The photo a long press asked to delete: asked first, as in the viewer.
    @State private var deleting: AlbumPhoto?

    private let columns = [GridItem(.adaptive(minimum: 104), spacing: Theme.Spacing.sm)]

    var body: some View {
        ZStack {
            SandyBackground()

            VStack(spacing: 0) {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                        .padding(.horizontal, Theme.Spacing.md)
                        .padding(.top, Theme.Spacing.sm)
                        .transition(.move(edge: .top).combined(with: .opacity))
                } else if store.offline {
                    OfflineBanner().padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
                }
                content
            }
        }
        .navigationTitle(lang.s("photos.title"))
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) {
                SandyButton(title: lang.s("photos.add"),
                            systemImage: "plus.circle.fill",
                            style: .secondary) {
                    store.notice = ""
                    showAdd = true
                }
            }
        }
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.8).reduced, value: store.photos.map(\.id))
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .fullScreenCover(item: $opened, onDismiss: openChatIfAsked) { open in
            PhotoViewer(store: store, ids: open.ids, current: open.id) { askAbout = $0 }
        }
        .confirmationDialog(lang.s("photos.deleteAsk"),
                            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                            titleVisibility: .visible, presenting: deleting) { photo in
            Button(lang.s("photos.delete"), role: .destructive) { store.delete(api: state.api, photo: photo) }
            Button(lang.s("common.cancel"), role: .cancel) {}
        } message: { _ in
            Text(lang.s("photos.deleteNote"))
        }
        .sheet(item: $groupSheet) { open in
            PhotoGroupSheet(store: store, group: open.group)
        }
        .sheet(isPresented: $showAdd, onDismiss: openJustAdded) {
            PhotoAddSheet { jpeg, name, album, id in
                await store.add(api: state.api, jpeg: jpeg, name: name, album: album, id: id)
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        if store.photos.isEmpty && !store.loading && store.selectedAlbum == nil
            && store.selectedGroup == nil && store.groups.isEmpty {
            // Only an album with no photos and no groups at all; an empty filter keeps the
            // strips so he can pick another.
            emptyView
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                    Text(lang.s("photos.intro"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .frame(maxWidth: .infinity, alignment: .leading)

                    searchField

                    if !store.albums.isEmpty { albumStrip }

                    PhotoGroupStrip(store: store) { groupSheet = GroupSheetOpen(group: nil) }

                    if let group = store.shownGroup {
                        PhotoGroupHeader(store: store, group: group) {
                            groupSheet = GroupSheetOpen(group: group)
                        }
                    }

                    LazyVGrid(columns: columns, spacing: Theme.Spacing.sm) {
                        ForEach(store.visiblePhotos(matching: query)) { photo in
                            photoCell(photo)
                        }
                    }
                    if store.hasMore {
                        // Reaching the end of the grid brings the next page.
                        MorePhotos(store: store)
                    }
                }
                .padding(Theme.Spacing.md)
                .padding(.bottom, Theme.Spacing.xxl)
            }
        }
    }

    private var searchField: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Image(systemName: "magnifyingglass")
                .foregroundColor(Theme.Colors.secondaryText)
            TextField(lang.s("photos.searchPlaceholder"), text: $query)
                .font(Theme.Typography.body)
                .textInputAutocapitalization(.never)
        }
        .padding(Theme.Spacing.sm)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.control).fill(Theme.Colors.surface))
    }

    /// شريط الألبومات (الوسوم) — "الكل" + كل وسم مع عدده. يصفّي الشبكة محليًا.
    private var albumStrip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Spacing.sm) {
                albumChip(name: nil, label: lang.s("photos.allAlbums"))
                ForEach(store.albums) { album in
                    albumChip(name: album.name, label: "\(album.name) (\(AppLocale.number(album.count)))")
                }
            }
        }
    }

    private func albumChip(name: String?, label: String) -> some View {
        let selected = store.selectedAlbum == name
        return Button {
            store.select(album: name, api: state.api)
        } label: {
            Text(label)
                .font(Theme.Typography.callout)
                .foregroundColor(selected ? Theme.Colors.onAccent : Theme.Colors.accentDeep)
                .padding(.vertical, Theme.Spacing.xs)
                .padding(.horizontal, Theme.Spacing.md)
                .background(
                    Group {
                        if selected {
                            Theme.Colors.accent
                        } else {
                            Color.clear
                        }
                    }
                )
                .clipShape(Capsule())
                .overlay(Capsule().stroke(Theme.Colors.accent.opacity(selected ? 0 : 0.35), lineWidth: 1))
        }
        .buttonStyle(.plain)
    }

    /// Every cell is the same square: a clear square sets the size and the photo fills it,
    /// cut at its edges. Sized by the photo itself, a tall or wide one spilled over its
    /// neighbours and the page looked piled up.
    private func photoCell(_ photo: AlbumPhoto) -> some View {
        Button {
            open(photo)
        } label: {
            square(photo)
        }
        .buttonStyle(PressScale())
        .accessibilityLabel(photo.name)
        .contextMenu {
            Button(role: .destructive) { deleting = photo } label: { Label(lang.s("photos.delete"),
                                                                           systemImage: "trash") }
        }
    }

    /// Opens a photo full screen, swiping through the ones the grid shows now.
    private func open(_ photo: AlbumPhoto) {
        opened = OpenedPhoto(id: photo.id, ids: store.visiblePhotos(matching: query).map(\.id))
    }

    /// A photo just added opens full screen once the add sheet has gone (two covers at once
    /// would not show).
    private func openJustAdded() {
        guard let photo = store.justAdded else { return }
        store.justAdded = nil
        query = ""
        open(photo)
    }

    /// «Ask Sandy about it» in the viewer: the chat, with the photo named in the field.
    private func openChatIfAsked() {
        guard let photo = askAbout else { return }
        askAbout = nil
        ChatPrefill.shared.open(String(format: lang.s("photos.askPrefill"), photo.name))
    }

    private func square(_ photo: AlbumPhoto) -> some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .frame(minWidth: 0, maxWidth: .infinity)
            .overlay { PhotoThumb(photo: photo, api: state.api) }
            .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control))
            .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.control))
    }

    private var emptyView: some View {
        VStack(spacing: Theme.Spacing.md) {
            Image(systemName: "photo.on.rectangle.angled")
                .scaledFont(Theme.Icon.xl, relativeTo: .largeTitle)
                .foregroundColor(Theme.Colors.accent.opacity(0.5))
            Text(lang.s("photos.empty"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .multilineTextAlignment(.center)
            SandyButton(title: lang.s("photos.add"),
                        systemImage: "plus.circle.fill") {
                store.notice = ""
                showAdd = true
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(.horizontal, Theme.Spacing.lg)
    }
}

/// The end of a photo grid: reaching it brings the next page; one that did not come is offered
/// again.
struct MorePhotos: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: PhotosStore

    var body: some View {
        Group {
            if store.moreFailed {
                Button { Task { await store.loadMore(api: state.api) } } label: {
                    Image(systemName: "arrow.clockwise").frame(minWidth: 44, minHeight: 44)
                }
                .accessibilityLabel(lang.s("common.retry"))
            } else {
                ProgressView().task(id: store.photos.count) { await store.loadMore(api: state.api) }
            }
        }
        .frame(maxWidth: .infinity)
    }
}

// MARK: - خلية الصورة (تجلب بايتاتها بنفسها)

/// One square of a grid: the photo's small copy, asked for at that size (a server from before
/// sizes sends the whole photo, made small here), kept on disk for the next opening and gone with
/// a sign-out. The fetch ends with the square off screen; one that did not come is tried again,
/// a little later each time, while the square shows.
struct PhotoThumb: View {
    let photo: AlbumPhoto
    let api: APIClient

    @State private var image: UIImage?

    var body: some View {
        ZStack {
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFill()
                    .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                    .clipped()
            } else {
                RoundedRectangle(cornerRadius: Theme.Radius.control)
                    .fill(Theme.Colors.surface)
                    .overlay(SkeletonBlock())
            }
        }
        .task(id: photo.id) {
            if image != nil { return }
            let key = photo.id as NSString
            if let cached = Self.cache.object(forKey: key) {
                image = cached
                return
            }
            var wait = 2.0
            while !Task.isCancelled {
                if let thumb = await Self.fetch(photo.id, api: api) {
                    Self.cache.setObject(thumb, forKey: key)
                    image = thumb
                    return
                }
                try? await Task.sleep(for: .seconds(wait))
                wait = min(wait * 2, 30)
            }
        }
    }

    private nonisolated static func diskKey(_ id: String) -> String { "photo.thumb.\(id)" }

    /// Off the main thread: the disk, the small copy's making and its decoding.
    private nonisolated static func fetch(_ id: String, api: APIClient) async -> UIImage? {
        let userId = api.currentUserId
        if let kept = DiskCache.load(Data.self, key: diskKey(id), userId: userId), let image = UIImage(data: kept) {
            return await image.byPreparingForDisplay() ?? image
        }
        let session = await AccountSession.generation
        guard let data = try? await api.photosThumb(id: id, side: Int(thumbPixels)),
              let full = UIImage(data: data) else { return nil }
        let thumb = await full.byPreparingThumbnail(ofSize: thumbSize(for: full.size)) ?? full
        if let small = thumb.jpegData(compressionQuality: 0.8), session == (await AccountSession.generation) {
            DiskCache.save(small, key: diskKey(id), userId: userId)
        }
        return thumb
    }

    /// A photo deleted: its small copy goes from the phone too.
    static func forget(_ id: String, userId: String?) {
        cache.removeObject(forKey: id as NSString)
        DiskCache.remove(key: diskKey(id), userId: userId)
    }

    /// LazyVGrid drops cells scrolled off screen; without this every scroll
    /// back re-downloaded and re-decoded the same photos.
    private static let cache: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.countLimit = 300
        return c
    }()

    /// Shortest side of a decoded thumbnail, in pixels (3x of the grid cell).
    private nonisolated static let thumbPixels: CGFloat = 320

    /// Aspect-preserving size whose shortest side is `thumbPixels`; never upscales.
    private nonisolated static func thumbSize(for size: CGSize) -> CGSize {
        let shortest = min(size.width, size.height)
        guard shortest > thumbPixels else { return size }
        let scale = thumbPixels / shortest
        return CGSize(width: (size.width * scale).rounded(), height: (size.height * scale).rounded())
    }
}

// MARK: - ورقة إضافة صورة

/// ورقة الإضافة: اختيار صورة من المكتبة + اسم/ألبوم اختياريين. تُرسل عبر closure
/// غير متزامن يرجّع نجاح/فشل لتقرّر الورقة هل تتقفل.
struct PhotoAddSheet: View {
    /// nil when it saved, else the line to show here.
    let onSubmit: (_ jpeg: Data, _ name: String, _ album: String, _ id: String) async -> String?

    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    @State private var pickedItem: PhotosPickerItem?
    /// What is sent: the picked photo made at most `PhotosStore.uploadMaxPixel` on its long side.
    @State private var jpeg: Data?
    /// The picked photo's id: tried again after a lost answer it is saved once.
    @State private var id = ClientID.make()
    @State private var image: UIImage?
    @State private var name = ""
    @State private var album = ""
    @State private var submitting = false
    @State private var problem: String?

    var body: some View {
        SandySheet(title: lang.s("photos.addTitle"),
                   action: SheetAction(title: lang.s("photos.save"), enabled: image != nil,
                                       busy: submitting, run: save),
                   detents: [.large]) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                // PhotosPicker builds its label off the main actor: resolve first.
                let pickTitle = lang.s(image == nil ? "photos.pick" : "photos.pickAgain")
                PhotosPicker(selection: $pickedItem, matching: .images) {
                    Label(pickTitle, systemImage: "photo.on.rectangle")
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                            .fill(Theme.Colors.surface))
                }

                if let image {
                    Image(uiImage: image)
                        .resizable().scaledToFit()
                        .frame(maxHeight: 220)
                        .frame(maxWidth: .infinity)
                        .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
                }

                if let problem {
                    SandyNotice(problem, kind: .gentleWarning)
                }

                SheetSection(title: lang.s("photos.namePrompt")) {
                    TextField(lang.s("photos.namePlaceholder"), text: $name).sheetField()
                }
                SheetSection(title: lang.s("photos.albumPrompt")) {
                    TextField(lang.s("photos.albumPlaceholder"), text: $album).sheetField()
                }
            }
        }
        .onChange(of: pickedItem) { _, item in loadPicked(item) }
    }

    private func loadPicked(_ item: PhotosPickerItem?) {
        guard let item else { return }
        problem = nil
        Task {
            // An iCloud photo with no connection, or a file that is not an image, says so.
            if let data = try? await item.loadTransferable(type: Data.self),
               let small = await ImageDownscale.smaller(data, maxPixel: PhotosStore.uploadMaxPixel),
               let img = UIImage(data: small) {
                guard item == pickedItem else { return }   // he picked another meanwhile
                jpeg = small
                image = img
                id = ClientID.make()
            } else {
                problem = lang.s("photos.errorPick")
            }
        }
    }

    private func save() {
        guard let jpeg, !submitting else { return }
        submitting = true
        problem = nil
        Task {
            let error = await onSubmit(jpeg,
                                       name.trimmingCharacters(in: .whitespacesAndNewlines),
                                       album.trimmingCharacters(in: .whitespacesAndNewlines), id)
            submitting = false
            if let error { problem = error } else { dismiss() }
        }
    }
}

// MARK: - النماذج

/// The group sheet: a new group (no `group`) or one to change.
struct GroupSheetOpen: Identifiable {
    let group: PhotoGroup?
    var id: String { group?.id ?? "new" }
}

/// A photo opened full screen and the ids it swipes through.
struct OpenedPhoto: Identifiable {
    let id: String
    let ids: [String]
}

/// صورة بالألبوم — تطابق عناصر GET /api/photos: id, name, caption, tags, albums, groups
/// (ids), created_at. البايتات تُجلب على حدة من /api/photos/<id>/file عند العرض.
struct AlbumPhoto: Identifiable, Codable, Equatable {
    let id: String
    let name: String
    let caption: String
    let tags: [String]
    let createdAt: String
    /// The albums he chose for it (the first of its tags).
    var albums: [String] = []
    /// The ids of the groups it is in.
    var groups: [String] = []

    init(id: String, name: String, caption: String, tags: [String], createdAt: String,
         albums: [String] = [], groups: [String] = []) {
        self.id = id
        self.name = name
        self.caption = caption
        self.tags = tags
        self.createdAt = createdAt
        self.albums = albums
        self.groups = groups
    }

    /// A copy kept on disk before albums and groups were read has neither.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        caption = try c.decode(String.self, forKey: .caption)
        tags = try c.decode([String].self, forKey: .tags)
        createdAt = try c.decode(String.self, forKey: .createdAt)
        albums = try c.decodeIfPresent([String].self, forKey: .albums) ?? []
        groups = try c.decodeIfPresent([String].self, forKey: .groups) ?? []
    }

    /// One item of the server's answer.
    init(server row: [String: Any]) {
        self.init(id: row["id"] as? String ?? "",
                  name: row["name"] as? String ?? "",
                  caption: row["caption"] as? String ?? "",
                  tags: row["tags"] as? [String] ?? [],
                  createdAt: row["created_at"] as? String ?? "",
                  albums: row["albums"] as? [String] ?? [],
                  groups: row["groups"] as? [String] ?? [])
    }

    /// When it was added, if the server said.
    var added: Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: createdAt) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: createdAt)
    }

    /// Its tags past the albums he chose (what the model saw in it).
    var smartTags: [String] { tags.filter { !albums.contains($0) } }
}

/// Photos that belong together (a trip, a place, an event, a person, a day, anything he
/// names), with their story. Matches the items of GET /api/photos/groups.
struct PhotoGroup: Identifiable, Codable, Equatable {
    let id: String
    var title: String
    var kind: String = ""
    var story: String = ""
    var people: [String] = []
    var place: String = ""
    var date: String = ""
    var count: Int = 0
    /// The id of a photo in it, to show on its card.
    var cover: String = ""

    init(id: String, title: String, kind: String = "", story: String = "", people: [String] = [],
         place: String = "", date: String = "", count: Int = 0, cover: String = "") {
        self.id = id
        self.title = title
        self.kind = kind
        self.story = story
        self.people = people
        self.place = place
        self.date = date
        self.count = count
        self.cover = cover
    }

    init(server row: [String: Any]) {
        self.init(id: row["id"] as? String ?? "",
                  title: row["title"] as? String ?? "",
                  kind: row["kind"] as? String ?? "",
                  story: row["story"] as? String ?? "",
                  people: row["people"] as? [String] ?? [],
                  place: row["place"] as? String ?? "",
                  date: row["date"] as? String ?? "",
                  count: (row["count"] as? NSNumber)?.intValue ?? 0,
                  cover: row["cover"] as? String ?? "")
    }

    /// Kind, place and date on one line, the ones he gave.
    var facts: [String] { [kind, place, date].filter { !$0.isEmpty } }

    var fields: PhotoGroupFields {
        PhotoGroupFields(title: title, kind: kind, story: story, people: people, place: place, date: date)
    }
}

/// What he writes about a group, as sent to the server.
struct PhotoGroupFields: Equatable {
    var title = ""
    var kind = ""
    var story = ""
    var people: [String] = []
    var place = ""
    var date = ""

    var body: [String: Any] {
        ["title": title, "kind": kind, "story": story, "people": people, "place": place, "date": date]
    }
}

/// ألبوم = وسم — تطابق عناصر GET /api/photos/albums: name, count.
struct PhotoAlbum: Identifiable, Codable {
    let name: String
    let count: Int
    var id: String { name }
}
