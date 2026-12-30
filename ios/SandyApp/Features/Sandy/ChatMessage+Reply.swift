import Foundation

extension ChatMessage {
    /// A line or two, said large on the screen while it is the last thing said.
    var isShort: Bool {
        text.count <= 140 && text.filter { $0 == "\n" }.count <= 2 && attachments.isEmpty && jobs.isEmpty
    }

    /// A whole reply into its bubble: its words, and all that shows under them.
    mutating func take(_ reply: ChatReply) {
        text = reply.reply
        attachments = reply.made
        liveJob = reply.liveJob
        boards = reply.boards
        jobs = reply.jobs
        parts = reply.parts
        robotVoice = reply.robotVoice
        allowanceLine = reply.allowanceLine
    }
}
