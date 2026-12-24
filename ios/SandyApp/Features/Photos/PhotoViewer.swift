import SwiftUI

/// The album full screen: swipe between the photos the grid showed, pinch or double tap to
/// zoom, and under the photo its name, what Sandy saw in it, its album and tags and when it
/// was added. Share it, save it to the phone, rename or move it, delete it (asked first), or
/// ask Sandy about it (the chat opens with the photo named in the field).
struct PhotoViewer: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    @ObservedObject var store: PhotosStore
    /// The photos it swipes through, by id, in the grid's order when it opened.
    let ids: [String]
    @State var current: String
    /// Set when he asks Sandy about the photo: the album opens the chat once this closes.
    let onAsk: (AlbumPhoto) -> Void

    @State private var images: [String: UIImage] = [:]
    @State private var saved: Set<String> = []
    @State private var showDetails = true
    @State private var askingDelete = false
    @State private var editing = false
    @State private var problem: String?

    /// The photos still in the album (a deleted one drops out), with their latest name.
    private var shown: [AlbumPhoto] {
        ids.compactMap { id in store.photos.first { $0.id == id } }
    }

    private var photo: AlbumPhoto? { shown.first { $0.id == current } }

    /// The ones kept decoded: this photo and the one on each side.
    private var near: Set<String> { Self.near(current, in: shown.map(\.id)) }

    static func near(_ id: String, in ids: [String]) -> Set<String> {
        guard let at = ids.firstIndex(of: id) else { return [id] }
        return Set(ids[max(0, at - 1)...min(ids.count - 1, at + 1)])
    }

    var body: some View {
        NavigationStack {
            TabView(selection: $current) {
                ForEach(shown) { p in
                    ZoomablePhoto(image: images[p.id])
                        .tag(p.id)
                        .task(id: near.contains(p.id)) {
                            if near.contains(p.id) { await load(p) } else { images[p.id] = nil }
                        }
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
            .background(Color.black.ignoresSafeArea())
            .onTapGesture {
                withAnimation(Animation.easeInOut(duration: 0.2).reduced) { showDetails.toggle() }
            }
            .safeAreaInset(edge: .bottom) { if showDetails, let photo { details(photo) } }
            .toolbar { toolbar }
            .toolbar(showDetails ? .visible : .hidden, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .confirmationDialog(lang.s("photos.deleteAsk"), isPresented: $askingDelete,
                                titleVisibility: .visible) {
                Button(lang.s("photos.delete"), role: .destructive) { deleteCurrent() }
                Button(lang.s("common.cancel"), role: .cancel) {}
            } message: {
                Text(lang.s("photos.deleteNote"))
            }
            .sheet(isPresented: $editing) {
                if let photo {
                    PhotoEditSheet(photo: photo) { name, album in
                        await store.change(api: state.api, photo: photo, name: name, album: album)
                    }
                    .tint(Theme.Colors.accent)
                }
            }
        }
        .tint(Theme.Colors.onFill)
        .onChange(of: shown.map(\.id)) { _, now in
            // The last photo deleted: nothing left to show.
            if now.isEmpty { dismiss() }
        }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button { dismiss() } label: { Image(systemName: "xmark") }
                .accessibilityLabel(lang.s("a11y.close"))
        }
        ToolbarItemGroup(placement: .primaryAction) {
            if let image = images[current] {
                Button {
                    let id = current
                    Task {
                        problem = nil
                        if await PhotoSaver.save(image) {
                            saved.insert(id)
                            Haptics.play(.success)
                            Announce.say(lang.s("photos.savedToPhone"))
                        } else {
                            problem = lang.s("photos.saveFailed")
                            showDetails = true
                            Announce.say(lang.s("photos.saveFailed"))
                        }
                    }
                } label: {
                    Image(systemName: saved.contains(current) ? "checkmark" : "square.and.arrow.down")
                }
                .accessibilityLabel(lang.s(saved.contains(current) ? "photos.savedToPhone" : "photos.saveToPhone"))
                ShareLink(item: Image(uiImage: image),
                          preview: SharePreview(photo?.name ?? "", image: Image(uiImage: image))) {
                    Image(systemName: "square.and.arrow.up")
                }
                .accessibilityLabel(lang.s("photos.share"))
            }
        }
    }

    /// Under the photo: what it is, then what he can do with it.
    private func details(_ photo: AlbumPhoto) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if !photo.name.isEmpty {
                Text(photo.name)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.onFill)
            }
            if !photo.caption.isEmpty, photo.caption != photo.name {
                Text(photo.caption)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.onFill.opacity(0.85))
                    .lineLimit(4)
            }
            // Its groups, then its albums, then what the model saw in it.
            let chips = store.groupTitles(of: photo).map { ($0, "square.stack.3d.up", true) }
                + photo.albums.map { ($0, "rectangle.stack", true) }
                + photo.smartTags.map { ($0, "tag", false) }
            if !chips.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Theme.Spacing.xs) {
                        ForEach(Array(chips.enumerated()), id: \.offset) { _, chip in
                            Label(chip.0, systemImage: chip.1)
                                .font(Theme.Typography.caption)
                                .foregroundColor(Theme.Colors.onFill)
                                .padding(.vertical, 4)
                                .padding(.horizontal, Theme.Spacing.sm)
                                .background(Capsule().fill(chip.2 ? Theme.Colors.accent.opacity(0.6)
                                                                  : Color.white.opacity(0.14)))
                        }
                    }
                }
            }
            if let added = photo.added {
                Text(String(format: lang.s("photos.added"), AppLocale.dateTime(added)))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.onFill.opacity(0.7))
            }
            if let problem {
                Text(problem)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
            }
            HStack(spacing: Theme.Spacing.sm) {
                barButton("photos.ask", "bubble.left.and.text.bubble.right") {
                    onAsk(photo)
                    dismiss()
                }
                barButton("photos.edit", "pencil") { editing = true }
                barButton("photos.delete", "trash") { askingDelete = true }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(Theme.Spacing.md)
        .background(Color.black.opacity(0.55))
    }

    private func barButton(_ key: String, _ icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(lang.s(key), systemImage: icon)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.onFill)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Color.white.opacity(0.14)))
        }
        .buttonStyle(PressScale())
    }

    private func load(_ photo: AlbumPhoto) async {
        if images[photo.id] != nil { return }
        if let cached = Self.cache.object(forKey: photo.id as NSString) {
            images[photo.id] = cached
            return
        }
        guard let data = try? await state.api.photosFile(id: photo.id),
              let full = UIImage(data: data) else { return }
        let image = await full.byPreparingForDisplay() ?? full
        Self.cache.setObject(image, forKey: photo.id as NSString,
                             cost: Int(image.size.width * image.scale * image.size.height * image.scale) * 4)
        if near.contains(photo.id) { images[photo.id] = image }
    }

    /// The next photo shows (or the one before, at the end); the grid takes it out at once.
    private func deleteCurrent() {
        guard let photo, let idx = shown.firstIndex(of: photo) else { return }
        let rest = shown.filter { $0.id != photo.id }
        if !rest.isEmpty { current = rest[min(idx, rest.count - 1)].id }
        store.delete(api: state.api, photo: photo)
    }

    /// Full-size photos already opened, so swiping back does not fetch them again; decoded, they
    /// are big, so by size and not only by count.
    private static let cache: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.countLimit = 20
        c.totalCostLimit = 96 << 20
        return c
    }()
}

/// One photo that pinches and double taps to zoom; dragged only while zoomed, so a swipe
/// at normal size moves to the next photo.
private struct ZoomablePhoto: View {
    let image: UIImage?

    @State private var scale: CGFloat = 1
    @State private var lastScale: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var lastOffset: CGSize = .zero

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFit()
                    .scaleEffect(scale)
                    .offset(offset)
                    .gesture(MagnificationGesture()
                        .onChanged { scale = min(5, max(1, lastScale * $0)) }
                        .onEnded { _ in
                            lastScale = scale
                            if scale == 1 { offset = .zero; lastOffset = .zero }
                        })
                    .highPriorityGesture(scale > 1 ? pan : nil)
                    .onTapGesture(count: 2) {
                        withAnimation(Animation.spring(response: 0.3).reduced) {
                            scale = scale > 1 ? 1 : 2.5
                            lastScale = scale
                            offset = .zero
                            lastOffset = .zero
                        }
                    }
            } else {
                ProgressView().tint(Theme.Colors.onFill)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var pan: some Gesture {
        DragGesture()
            .onChanged { v in
                offset = CGSize(width: lastOffset.width + v.translation.width,
                                height: lastOffset.height + v.translation.height)
            }
            .onEnded { _ in lastOffset = offset }
    }
}

/// Rename a photo or move it to another album; an empty album takes it out of its album.
struct PhotoEditSheet: View {
    let photo: AlbumPhoto
    /// nil when it saved, else the line to show here. A field left as it was is sent as nil.
    let onSave: (_ name: String?, _ album: String?) async -> String?

    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var album = ""
    @State private var saving = false
    @State private var problem: String?

    var body: some View {
        SandySheet(title: lang.s("photos.editTitle"),
                   action: SheetAction(title: lang.s("photos.save"), enabled: !saving,
                                       busy: saving, run: save),
                   detents: [.medium, .large]) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                if let problem { SandyNotice(problem, kind: .gentleWarning) }
                SheetSection(title: lang.s("photos.editName")) {
                    TextField(lang.s("photos.namePlaceholder"), text: $name).sheetField()
                }
                SheetSection(title: lang.s("photos.editAlbum")) {
                    TextField(lang.s("photos.albumPlaceholder"), text: $album).sheetField()
                    Text(lang.s("photos.editAlbumNote"))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            }
        }
        .onAppear {
            name = photo.name
            album = photo.albums.first ?? ""
        }
    }

    private func save() {
        let newName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let newAlbum = album.trimmingCharacters(in: .whitespacesAndNewlines)
        let sendName = (newName.isEmpty || newName == photo.name) ? nil : newName
        let sendAlbum = newAlbum == (photo.albums.first ?? "") ? nil : newAlbum
        guard sendName != nil || sendAlbum != nil else { dismiss(); return }
        saving = true
        problem = nil
        Task {
            let error = await onSave(sendName, sendAlbum)
            saving = false
            if let error { problem = error } else { dismiss() }
        }
    }
}
