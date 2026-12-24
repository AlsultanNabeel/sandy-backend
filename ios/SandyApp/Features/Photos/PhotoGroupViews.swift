import SwiftUI

/// Groups in the album: photos that belong together (a trip, a place, an event, a person, a
/// day, anything he names), each with its story. Sandy makes them from the chat too; here he
/// sees them, opens one, and makes or changes one by hand.

/// A row of group cards (cover, title, how many) and a card to make a new one. A tap shows
/// that group's photos in the grid; again shows them all.
struct PhotoGroupStrip: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: PhotosStore
    let onNew: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(lang.s("photos.groups"))
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.secondaryText)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                    newCard
                    ForEach(store.groups) { group in card(group) }
                }
            }
        }
    }

    private var newCard: some View {
        Button(action: onNew) {
            VStack(spacing: Theme.Spacing.xs) {
                RoundedRectangle(cornerRadius: Theme.Radius.control)
                    .stroke(Theme.Colors.accent.opacity(0.5), style: StrokeStyle(lineWidth: 1.5, dash: [5]))
                    .frame(width: 84, height: 84)
                    .overlay(Image(systemName: "plus").foregroundColor(Theme.Colors.accent))
                Text(lang.s("photos.groupNew"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.accentDeep)
                    .lineLimit(1)
            }
            .frame(width: 84)
        }
        .buttonStyle(PressScale())
    }

    private func card(_ group: PhotoGroup) -> some View {
        let selected = store.selectedGroup == group.id
        return Button {
            store.select(group: group.id, api: state.api)
        } label: {
            VStack(spacing: Theme.Spacing.xs) {
                Color.clear
                    .frame(width: 84, height: 84)
                    .overlay {
                        if group.cover.isEmpty {
                            RoundedRectangle(cornerRadius: Theme.Radius.control)
                                .fill(Theme.Colors.surface)
                                .overlay(Image(systemName: "square.stack.3d.up")
                                    .foregroundColor(Theme.Colors.accent.opacity(0.6)))
                        } else {
                            PhotoThumb(photo: AlbumPhoto(id: group.cover, name: "", caption: "",
                                                         tags: [], createdAt: ""),
                                       api: state.api)
                        }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control))
                    .overlay(RoundedRectangle(cornerRadius: Theme.Radius.control)
                        .stroke(Theme.Colors.accent, lineWidth: selected ? 3 : 0))
                Text(group.title)
                    .font(Theme.Typography.caption.weight(.semibold))
                    .foregroundColor(Theme.Colors.primaryText)
                    .lineLimit(1)
                Text(String(format: lang.s("photos.groupCount"), AppLocale.number(group.count)))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            .frame(width: 84)
        }
        .buttonStyle(PressScale())
        .accessibilityLabel(group.title)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// Over the grid while a group is open: its title, kind, place and date, the people in it,
/// its story, and changing or deleting it (asked first; its photos stay).
struct PhotoGroupHeader: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: PhotosStore
    let group: PhotoGroup
    let onEdit: () -> Void

    @State private var askingDelete = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(group.title)
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
            if !group.facts.isEmpty {
                Text(group.facts.joined(separator: lang.s("common.listSeparator")))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            if !group.people.isEmpty {
                Label(group.people.joined(separator: lang.s("common.listSeparator")),
                      systemImage: "person.2")
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            if !group.story.isEmpty {
                Text(group.story)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: Theme.Spacing.sm) {
                SandyButton(title: lang.s("photos.groupEdit"), systemImage: "pencil",
                            style: .secondary, action: onEdit)
                SandyButton(title: lang.s("photos.groupDelete"), systemImage: "trash",
                            style: .secondary) { askingDelete = true }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.control).fill(Theme.Colors.surface))
        .confirmationDialog(lang.s("photos.groupDeleteAsk"), isPresented: $askingDelete,
                            titleVisibility: .visible) {
            Button(lang.s("photos.groupDelete"), role: .destructive) {
                store.deleteGroup(api: state.api, group: group)
            }
            Button(lang.s("common.cancel"), role: .cancel) {}
        } message: {
            Text(lang.s("photos.groupDeleteNote"))
        }
    }
}

/// Make a group or change one: what it is (title, kind, story, people, place, date) and
/// which of the album's photos are in it, ticked on a grid.
struct PhotoGroupSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: PhotosStore
    /// The whole album, a page at a time: the grid under the sheet shows only what is picked there.
    @StateObject private var album = PhotosStore()
    /// nil for a new group.
    let group: PhotoGroup?
    /// Photos ticked when it opens (a new group from the photo open full screen).
    var preselected: [String] = []

    @State private var fields = PhotoGroupFields()
    @State private var people = ""
    @State private var picked: Set<String> = []
    @State private var before: Set<String> = []
    @State private var saving = false
    @State private var problem: String?

    private let columns = [GridItem(.adaptive(minimum: 72), spacing: Theme.Spacing.xs)]

    var body: some View {
        SandySheet(title: lang.s(group == nil ? "photos.groupNew" : "photos.groupEdit"),
                   action: SheetAction(title: lang.s("photos.save"),
                                       enabled: !fields.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                           && !saving,
                                       busy: saving, run: save),
                   detents: [.large]) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                if let problem { SandyNotice(problem, kind: .gentleWarning) }
                SheetSection(title: lang.s("photos.groupTitle")) {
                    TextField(lang.s("photos.groupTitlePlaceholder"), text: $fields.title).sheetField()
                }
                SheetSection(title: lang.s("photos.groupKind")) {
                    TextField(lang.s("photos.groupKindPlaceholder"), text: $fields.kind).sheetField()
                }
                SheetSection(title: lang.s("photos.groupStory")) {
                    TextField(lang.s("photos.groupStoryPlaceholder"), text: $fields.story, axis: .vertical)
                        .lineLimit(3...8)
                        .sheetField()
                }
                SheetSection(title: lang.s("photos.groupPeople")) {
                    TextField(lang.s("photos.groupPeoplePlaceholder"), text: $people).sheetField()
                }
                SheetSection(title: lang.s("photos.groupPlace")) {
                    TextField(lang.s("photos.groupPlacePlaceholder"), text: $fields.place).sheetField()
                }
                SheetSection(title: lang.s("photos.groupDate")) {
                    TextField(lang.s("photos.groupDatePlaceholder"), text: $fields.date).sheetField()
                }
                SheetSection(title: String(format: lang.s("photos.groupPhotos"),
                                           AppLocale.number(picked.count))) {
                    LazyVGrid(columns: columns, spacing: Theme.Spacing.xs) {
                        ForEach(album.photos) { photo in tickable(photo) }
                    }
                    if !album.notice.isEmpty { SandyNotice(album.notice, kind: .gentleWarning) }
                    if album.hasMore { MorePhotos(store: album) } else if album.loading { ProgressView() }
                }
            }
        }
        .onAppear(perform: fill)
        .task { await album.load(api: state.api) }
        .onChange(of: album.photos) { _, now in tickMembers(now) }
    }

    /// The group's photos as their page comes, ticked once: one he took off stays off.
    private func tickMembers(_ photos: [AlbumPhoto]) {
        guard let group else { return }
        let new = Set(photos.filter { $0.groups.contains(group.id) }.map(\.id)).subtracting(before)
        before.formUnion(new)
        picked.formUnion(new)
    }

    private func tickable(_ photo: AlbumPhoto) -> some View {
        let on = picked.contains(photo.id)
        return Button {
            if on { picked.remove(photo.id) } else { picked.insert(photo.id) }
            Haptics.play(.selection)
        } label: {
            Color.clear
                .aspectRatio(1, contentMode: .fit)
                .overlay { PhotoThumb(photo: photo, api: state.api) }
                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control))
                .overlay(alignment: .topTrailing) {
                    Image(systemName: on ? "checkmark.circle.fill" : "circle")
                        .foregroundColor(on ? Theme.Colors.accent : Theme.Colors.onFill)
                        .background(Circle().fill(Color.black.opacity(on ? 0 : 0.25)))
                        .padding(4)
                }
                .opacity(on ? 1 : 0.75)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(photo.name)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func fill() {
        if let group {
            fields = group.fields
            people = group.people.joined(separator: lang.s("common.listSeparator"))
            tickMembers(store.photos)
        }
        picked.formUnion(preselected)
    }

    private func save() {
        guard !saving else { return }
        var out = fields
        out.title = out.title.trimmingCharacters(in: .whitespacesAndNewlines)
        out.people = PhotoGroupSheet.names(people)
        let add = picked.subtracting(before).sorted()
        let remove = before.subtracting(picked).sorted()
        saving = true
        problem = nil
        Task {
            let error = await store.saveGroup(api: state.api, id: group?.id, fields: out,
                                              add: add, remove: remove)
            saving = false
            if let error { problem = error } else { dismiss() }
        }
    }

    /// Names typed with commas (Arabic or Latin) or on separate lines.
    static func names(_ text: String) -> [String] {
        text.components(separatedBy: CharacterSet(charactersIn: ",،\n"))
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
    }
}
