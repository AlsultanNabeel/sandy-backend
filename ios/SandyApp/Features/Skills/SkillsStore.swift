import SwiftUI

/// Who sees the Skills screen: an account the server turned `skills` on for (`SANDY_FLAGS`).
enum SkillsAccess {
    static let flag = "skills"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// His skills, one opened whole, an older version read, and his permission for a draft to
/// turn on by itself (`APIClient+Skills`). The words are changed by talk only.
@MainActor
final class SkillsStore: LoadableStore {
    @Published var skills: [Skill] = []
    @Published var auto = false
    @Published var opened: SkillDetail?

    func load(api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let r = try await api.skills()
            guard isCurrentLoad(gen) else { return }
            skills = r.skills
            auto = r.auto
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("skills.loadFailed") }
        }
    }

    /// Again, quietly: a change made by talk or on another phone (`SkillsFollow`).
    func refresh(api: APIClient) async {
        guard !loading, let r = try? await api.skills() else { return }
        skills = r.skills
        auto = r.auto
        if let id = opened?.skill.id { opened = try? await api.skill(id: id) }
    }

    func open(_ id: String, api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        do {
            let detail = try await api.skill(id: id)
            guard isCurrentLoad(gen) else { return }
            opened = detail
        } catch {
            if !error.isCancellation, isCurrentLoad(gen) { notify("skills.loadFailed") }
        }
    }

    /// An older version's words, read only; nil (with a notice) when it cannot be read.
    func words(_ id: String, version: Int, api: APIClient) async -> SkillWords? {
        clearNotice()
        do {
            return try await api.skillVersion(id: id, version: version)
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("skills.loadFailed")
        }
        return nil
    }

    func activate(_ id: String, api: APIClient) async {
        await change(id, api: api) { try await api.activateSkill(id: id) }
    }

    func setPaused(_ paused: Bool, id: String, api: APIClient) async {
        await change(id, api: api) {
            if paused { try await api.pauseSkill(id: id) } else { try await api.resumeSkill(id: id) }
        }
    }

    /// Going back is a new version copied from the old one; the server's words when it refuses.
    func rollback(_ id: String, to version: Int, api: APIClient) async {
        await change(id, api: api) { try await api.rollbackSkill(id: id, to: version) }
    }

    func remove(_ id: String, api: APIClient) async -> Bool {
        clearNotice()
        do {
            try await api.removeSkill(id: id)
            skills.removeAll { $0.id == id }
            if opened?.skill.id == id { opened = nil }
            return true
        } catch {
            notify("skills.saveFailed")
            return false
        }
    }

    /// Shown at once; put back when the server did not take it.
    func setAuto(_ on: Bool, api: APIClient) async {
        let before = auto
        auto = on
        clearNotice()
        do {
            try await api.setSkillsAuto(on)
        } catch {
            auto = before
            notify("skills.saveFailed")
        }
    }

    /// One change, then the skill and the list as the server keeps them.
    private func change(_ id: String, api: APIClient, _ call: () async throws -> Void) async {
        clearNotice()
        do {
            try await call()
            opened = try await api.skill(id: id)
            if let r = try? await api.skills() { skills = r.skills; auto = r.auto }
        } catch let error as APIError {
            notice = error.message
        } catch {
            notify("skills.saveFailed")
        }
    }
}
