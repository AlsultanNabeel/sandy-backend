import Foundation

// The people he talks about (`api/people_api.py`, behind the `people` switch): who each is to
// him, their work, his notes, and the last thing he said of them. What he writes here is kept
// as he wrote it; a refusal comes back in the server's own words.

struct Person: Decodable, Identifiable, Hashable {
    let id: String
    var name: String
    var relation: String
    var work: String
    var notes: [String]
    let mentions: Int
    let last: PersonLast?

    struct PersonLast: Decodable, Hashable {
        let about: String
        let via: String
    }

    enum CodingKeys: String, CodingKey { case id, name, relation, work, notes, mentions, last }

    init(id: String, name: String, relation: String = "", work: String = "", notes: [String] = [],
         mentions: Int = 0, last: PersonLast? = nil) {
        self.id = id
        self.name = name
        self.relation = relation
        self.work = work
        self.notes = notes
        self.mentions = mentions
        self.last = last
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        relation = try c.decodeIfPresent(String.self, forKey: .relation) ?? ""
        work = try c.decodeIfPresent(String.self, forKey: .work) ?? ""
        notes = try c.decodeIfPresent([String].self, forKey: .notes) ?? []
        mentions = try c.decodeIfPresent(Int.self, forKey: .mentions) ?? 0
        last = try c.decodeIfPresent(PersonLast.self, forKey: .last)
    }

    /// «أخوه · مدير مشاريع», what the list shows under the name.
    var line: String { [relation, work].filter { !$0.isEmpty }.joined(separator: " · ") }
}

/// What he wrote on the person's sheet.
struct PersonChange: Encodable, Equatable {
    var name: String
    var relation: String
    var work: String
    var notes: [String]
}

private struct PeopleResponse: Decodable {
    let people: [Person]
    let max: Int
}

private struct PersonResponse: Decodable { let person: Person }

private struct PersonAdd: Encodable {
    let name: String
    let relation: String
    let work: String
}

extension APIClient {
    func people() async throws -> (people: [Person], max: Int) {
        let r: PeopleResponse = try await fetch("/api/people")
        return (r.people, r.max)
    }

    func addPerson(_ change: PersonChange) async throws -> Person {
        let r: PersonResponse = try await fetch("/api/people", method: "POST",
                                                body: PersonAdd(name: change.name, relation: change.relation,
                                                                work: change.work))
        return r.person
    }

    func changePerson(id: String, _ change: PersonChange) async throws -> Person {
        let r: PersonResponse = try await fetch("/api/people/\(URLEscape.segment(id))", method: "PATCH",
                                                body: change)
        return r.person
    }

    func removePerson(id: String) async throws {
        try await send("/api/people/\(URLEscape.segment(id))", method: "DELETE")
    }
}
