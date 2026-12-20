import Foundation

/// Undo and redo for the editor: whole documents, which are small values, so a step back is a
/// swap and never a replay. A new edit after an undo empties redo, as everywhere on iOS.
struct LayoutHistory<State: Equatable> {
    private(set) var past: [State] = []
    private(set) var future: [State] = []
    let limit: Int

    init(limit: Int = 50) { self.limit = max(1, limit) }

    var canUndo: Bool { !past.isEmpty }
    var canRedo: Bool { !future.isEmpty }

    /// Call with the state as it was before an edit. An edit that changed nothing records
    /// nothing, so Undo never does nothing.
    mutating func record(_ before: State, now: State) {
        guard before != now else { return }
        past.append(before)
        if past.count > limit { past.removeFirst(past.count - limit) }
        future.removeAll()
    }

    mutating func undo(from current: State) -> State? {
        guard let back = past.popLast() else { return nil }
        future.append(current)
        return back
    }

    mutating func redo(from current: State) -> State? {
        guard let forward = future.popLast() else { return nil }
        past.append(current)
        return forward
    }

    mutating func clear() {
        past.removeAll()
        future.removeAll()
    }
}
