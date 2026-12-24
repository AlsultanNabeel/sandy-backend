import SwiftUI
import PhotosUI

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
