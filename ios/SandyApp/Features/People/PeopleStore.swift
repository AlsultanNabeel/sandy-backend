import SwiftUI

/// Who sees «ناسي»: an account the server turned `people` on for (`SANDY_FLAGS`).
enum PeopleAccess {
    static let flag = "people"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// The people he talks about (`APIClient+People`): read, added, changed and removed. A refusal is
/// the server's own words, in his language.
@MainActor
final class PeopleStore: LoadableStore {
    @Published var people: [Person] = []
    @Published var max = 300

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let page = try await api.people()
            guard isCurrentLoad(gen) else { return }
            // One removed with «تراجع» still offered stays out until its delete is sent.
            people = page.people.filter { !UndoCenter.shared.hidden.contains($0.id) }
            max = page.max
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("people.loadFailed") }
        }
    }

    /// Kept on the server first; true when it was. A new one goes on top.
    func save(_ change: PersonChange, id: String?, api: APIClient) async -> Bool {
        clearNotice()
        do {
            let person: Person
            if let id {
                person = try await api.changePerson(id: id, change)
            } else {
                person = try await api.addPerson(change)
            }
            if let i = people.firstIndex(where: { $0.id == person.id }) {
                people[i] = person
            } else {
                people.insert(person, at: 0)
            }
            return true
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("people.saveFailed")
        }
        return false
    }

    /// Gone from the list at once with «تراجع» on the bar; the server hears of it only when
    /// the offer ends, so undoing it puts nothing back there (`deleteWithUndo`).
    func remove(_ person: Person, api: APIClient) {
        guard let idx = people.firstIndex(where: { $0.id == person.id }) else { return }
        deleteWithUndo(person.name, id: person.id,
                       remove: { self.people.remove(at: idx) },
                       restore: {
                           if !self.people.contains(where: { $0.id == person.id }) {
                               self.people.insert(person, at: min(idx, self.people.count))
                           }
                       },
                       call: { try await api.removePerson(id: person.id) })
    }
}
