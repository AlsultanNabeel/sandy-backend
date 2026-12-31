import Foundation

extension ChatMessage {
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
