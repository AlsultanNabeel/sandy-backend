import SwiftUI

extension Notification.Name {
    /// Sandy changed the blocks from chat (a reply, or a reply taken back): the tabs reload.
    static let sandyBlocksChanged = Notification.Name("sandyBlocksChanged")
    /// A task changed away from the Tasks screen (the server's `{"sync": "tasks"}`).
    static let sandyTasksChanged = Notification.Name("sandyTasksChanged")
    /// A skill changed away from the Skills screen (the server's `{"sync": "skills"}`).
    static let sandySkillsChanged = Notification.Name("sandySkillsChanged")
    /// One of his tables changed away from this phone (the server's `{"sync": "tables"}`).
    static let sandyTablesChanged = Notification.Name("sandyTablesChanged")
    /// One of his pages changed away from its screen (a press, or the server's `{"sync": "boards"}`).
    static let sandyBoardsChanged = Notification.Name("sandyBoardsChanged")
}
