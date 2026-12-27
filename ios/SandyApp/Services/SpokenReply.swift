import Foundation

/// What of a reply is read aloud: its words with no Markdown marks, links or code, in pieces
/// short enough for one speech each, cut where a sentence ends.
enum SpokenReply {
    /// The first piece is short, so she begins soon.
    static let firstPiece = 300
    static let piece = 700

    static func words(_ text: String) -> String {
        let said = ChatMarkdown.blocks(text).compactMap { block -> String? in
            if case .code = block { return nil }
            if case .rule = block { return nil }
            if case .table(let header, let rows) = block {
                return ([header] + rows).map { $0.map(ChatMarkdown.words).joined(separator: "، ") }
                    .joined(separator: "\n")
            }
            return ChatMarkdown.plain(block)
        }.joined(separator: "\n")
        return said.replacingOccurrences(of: #"(https?|sandy)://\S+"#, with: "", options: .regularExpression)
            .replacingOccurrences(of: "[•*`]+", with: "", options: .regularExpression)
            .split(separator: "\n")
            .map { $0.split(separator: " ").joined(separator: " ") }
            .filter { !$0.isEmpty }
            .joined(separator: "\n")
    }

    static func pieces(_ text: String) -> [String] {
        var out: [String] = []
        var rest = Substring(words(text))
        while !rest.isEmpty {
            let limit = out.isEmpty ? firstPiece : piece
            guard rest.count > limit else { out.append(String(rest)); break }
            let head = rest.prefix(limit)
            // The last sentence's end, else the last comma, else the last space, else hard.
            let at = breaking(head, at: ".!?؟…\n", in: rest) ?? breaking(head, at: "،,;:", in: rest)
                ?? head.lastIndex(of: " ")
            let end = at.map { rest.index(after: $0) } ?? head.endIndex
            out.append(rest[..<end].trimmingCharacters(in: .whitespacesAndNewlines))
            rest = rest[end...].drop { $0.isWhitespace }
        }
        return out.filter { !$0.isEmpty }
    }

    /// The last of `marks` in `head` with a space after it: the dot in «3.5» ends nothing.
    private static func breaking(_ head: Substring, at marks: String, in rest: Substring) -> String.Index? {
        head.indices.last { marks.contains(head[$0]) && ($0 == rest.index(before: rest.endIndex)
            || rest[rest.index(after: $0)].isWhitespace || head[$0].isNewline) }
    }
}
