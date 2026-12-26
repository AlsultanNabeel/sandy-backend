import SwiftUI
import UIKit

/// Sandy's replies carry Markdown. It is read here and shown as what it means: headings,
/// lists, quotes, code, tables and links, never as its marks. Our own small reader: the
/// system's parser only reads the marks inside a line, not the blocks.
///
/// A reply still streaming in reads the same way: an unclosed code fence is code so far, and
/// a half-written mark inside a line stays text until it closes.
enum MarkdownBlock: Equatable {
    case paragraph(String)
    case heading(Int, String)
    /// `start`: the number its first item carries.
    case list(ordered: Bool, items: [String], start: Int = 1)
    case quote(String)
    case code(language: String, body: String)
    case table(header: [String], rows: [[String]])
    case rule
}

enum ChatMarkdown {
    // MARK: Blocks

    static func blocks(_ text: String) -> [MarkdownBlock] {
        if let kept = cache.object(forKey: text as NSString) { return kept.blocks }
        let read = parse(text)
        // The steps of a reply on its way are read once each: only the last is worth keeping,
        // or one long reply pushes the whole chat's out.
        if let last = newest, text.hasPrefix(last) { cache.removeObject(forKey: last as NSString) }
        newest = text
        cache.setObject(Kept(read), forKey: text as NSString)
        return read
    }

    /// The last text read (the screen's thread only).
    private static var newest: String?

    private final class Kept {
        let blocks: [MarkdownBlock]
        init(_ blocks: [MarkdownBlock]) { self.blocks = blocks }
    }

    /// A reply is read once, not on every redraw of the chat.
    private static let cache: NSCache<NSString, Kept> = {
        let cache = NSCache<NSString, Kept>()
        cache.countLimit = 200
        return cache
    }()

    private static func parse(_ text: String) -> [MarkdownBlock] {
        let lines = text.replacingOccurrences(of: "\r\n", with: "\n")
            .split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        var blocks: [MarkdownBlock] = []
        var paragraph: [String] = []
        func endParagraph() {
            if !paragraph.isEmpty { blocks.append(.paragraph(paragraph.joined(separator: "\n"))) }
            paragraph = []
        }

        var i = 0
        while i < lines.count {
            let line = lines[i]
            let trimmed = line.trimmingCharacters(in: .whitespaces)

            // Backticks again on the same line: code inside a sentence, not a block's opening.
            if trimmed.hasPrefix("```"), !trimmed.drop(while: { $0 == "`" }).contains("`") {
                endParagraph()
                blocks.append(readCode(lines, &i, fence: trimmed))
                continue
            }
            if trimmed.isEmpty { endParagraph(); i += 1; continue }
            if let (level, title) = heading(trimmed) {
                endParagraph(); blocks.append(.heading(level, title)); i += 1; continue
            }
            if isRule(trimmed) { endParagraph(); blocks.append(.rule); i += 1; continue }
            if trimmed.hasPrefix(">") {
                endParagraph()
                blocks.append(readQuote(lines, &i))
                continue
            }
            if let ordered = item(trimmed)?.ordered {
                endParagraph()
                blocks.append(readList(lines, &i, ordered: ordered))
                continue
            }
            if trimmed.hasPrefix("|"), i + 1 < lines.count, isTableLine(lines[i + 1]) {
                endParagraph()
                blocks.append(readTable(lines, &i, header: trimmed))
                continue
            }
            paragraph.append(trimmed)
            i += 1
        }
        endParagraph()
        return blocks
    }

    /// A fenced code block from its opening fence; `i` ends past the closing one.
    private static func readCode(_ lines: [String], _ i: inout Int, fence: String) -> MarkdownBlock {
        let language = String(fence.dropFirst(3)).trimmingCharacters(in: .whitespaces)
        var body: [String] = []
        i += 1
        while i < lines.count, !lines[i].trimmingCharacters(in: .whitespaces).hasPrefix("```") {
            body.append(lines[i])
            i += 1
        }
        // Still streaming, the fence is not closed: what came so far is code.
        while body.last?.trimmingCharacters(in: .whitespaces).isEmpty == true { body.removeLast() }
        i += 1
        return .code(language: language, body: body.joined(separator: "\n"))
    }

    private static func readQuote(_ lines: [String], _ i: inout Int) -> MarkdownBlock {
        var quoted: [String] = []
        while i < lines.count {
            let t = lines[i].trimmingCharacters(in: .whitespaces)
            guard t.hasPrefix(">") else { break }
            quoted.append(String(t.dropFirst()).trimmingCharacters(in: .whitespaces))
            i += 1
        }
        return .quote(quoted.joined(separator: "\n"))
    }

    private static func readList(_ lines: [String], _ i: inout Int, ordered: Bool) -> MarkdownBlock {
        var items: [String] = []
        // A paragraph between two items ends the list: the one after it counts on from its own number.
        let first = lines[i].trimmingCharacters(in: .whitespaces)
        let start = ordered ? Int(Digits.latin(String(first.prefix { $0.isNumber }))) ?? 1 : 1
        while i < lines.count {
            let t = lines[i].trimmingCharacters(in: .whitespaces)
            let indented = lines[i].first?.isWhitespace == true
            // A blank line between two items of one list keeps it one list (and its count),
            // and so does one before a point indented under a numbered item.
            if t.isEmpty, i + 1 < lines.count,
               let after = item(lines[i + 1].trimmingCharacters(in: .whitespaces)),
               after.ordered == ordered
                || (ordered && !after.ordered && !items.isEmpty && lines[i + 1].first?.isWhitespace == true) {
                i += 1
                continue
            }
            if let found = item(t), found.ordered == ordered {
                items.append(found.text)
            } else if ordered, !items.isEmpty, let found = item(t), !found.ordered {
                // Points under a numbered item are that item's own. Read as a list of
                // their own, every item after them was numbered 1 again (16 Dec 2026).
                items[items.count - 1] += "\n• " + found.text
            } else if ordered, !items.isEmpty, indented, !t.isEmpty {
                // A line indented under a numbered item goes on with it.
                items[items.count - 1] += "\n" + t
            } else {
                break
            }
            i += 1
        }
        return .list(ordered: ordered, items: items, start: start)
    }

    private static func readTable(_ lines: [String], _ i: inout Int, header line: String) -> MarkdownBlock {
        let header = cells(line)
        var rows: [[String]] = []
        i += 2
        while i < lines.count {
            let t = lines[i].trimmingCharacters(in: .whitespaces)
            guard t.hasPrefix("|") else { break }
            rows.append(cells(t))
            i += 1
        }
        return .table(header: header, rows: rows)
    }

    private static func heading(_ line: String) -> (Int, String)? {
        let hashes = line.prefix { $0 == "#" }.count
        guard (1...6).contains(hashes) else { return nil }
        let rest = line.dropFirst(hashes)
        guard rest.first == " " else { return nil }
        return (hashes, rest.trimmingCharacters(in: .whitespaces))
    }

    private static func isRule(_ line: String) -> Bool {
        let marks = line.filter { $0 != " " }
        guard marks.count >= 3, let first = marks.first, "-*_".contains(first) else { return false }
        return marks.allSatisfy { $0 == first }
    }

    private static let orderedMark = try? NSRegularExpression(pattern: #"^\d{1,3}[.)]\s+"#)

    private static func item(_ line: String) -> (ordered: Bool, text: String)? {
        for mark in ["- ", "* ", "• "] where line.hasPrefix(mark) {
            return (false, String(line.dropFirst(mark.count)).trimmingCharacters(in: .whitespaces))
        }
        let whole = NSRange(line.startIndex..., in: line)
        if let m = orderedMark?.firstMatch(in: line, range: whole), let r = Range(m.range, in: line) {
            return (true, String(line[r.upperBound...]).trimmingCharacters(in: .whitespaces))
        }
        return nil
    }

    private static func isTableLine(_ line: String) -> Bool {
        let t = line.trimmingCharacters(in: .whitespaces)
        guard t.contains("-"), t.contains("|") else { return false }
        return t.allSatisfy { "|-: ".contains($0) }
    }

    private static func cells(_ line: String) -> [String] {
        var t = Substring(line)
        if t.hasPrefix("|") { t = t.dropFirst() }
        if t.hasSuffix("|") { t = t.dropLast() }
        return t.split(separator: "|", omittingEmptySubsequences: false)
            .map { $0.trimmingCharacters(in: .whitespaces) }
    }

    // MARK: Inside a line

    /// Bold, italic, struck, `code` and [links](…) read; bare addresses made links too.
    static func inline(_ text: String) -> AttributedString {
        if let kept = lines.object(forKey: text as NSString) { return kept.line }
        let read = readInline(text)
        lines.setObject(KeptLine(read), forKey: text as NSString)
        return read
    }

    private final class KeptLine {
        let line: AttributedString
        init(_ line: AttributedString) { self.line = line }
    }

    /// A line is read once: its row is drawn again each time it scrolls back on screen.
    private static let lines: NSCache<NSString, KeptLine> = {
        let cache = NSCache<NSString, KeptLine>()
        cache.countLimit = 1000
        return cache
    }()

    private static func readInline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            interpretedSyntax: .inlineOnlyPreservingWhitespace,
            failurePolicy: .returnPartiallyParsedIfPossible)
        let read = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        return Linked.link(read)
    }

    /// The reply as plain words, for copy, share and VoiceOver.
    static func plain(_ text: String) -> String {
        blocks(text).map { plain($0) }.joined(separator: "\n\n")
    }

    /// The words of one line, its marks read.
    static func words(_ s: String) -> String { String(inline(s).characters) }

    static func plain(_ block: MarkdownBlock) -> String {
        switch block {
        case .paragraph(let s), .quote(let s): return words(s)
        case .heading(_, let s): return words(s)
        case .list(let ordered, let items, let start):
            return items.enumerated()
                .map { (ordered ? "\($0.offset + start). " : "• ") + words($0.element) }
                .joined(separator: "\n")
        case .code(_, let body): return body
        case .table(let header, let rows):
            return ([header] + rows).map { $0.map(words).joined(separator: " | ") }.joined(separator: "\n")
        case .rule: return "—"
        }
    }
}

// MARK: - Shown

/// A reply of Sandy's, read: one view per block.
struct MarkdownText: View {
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm + 2) {
            ForEach(Array(ChatMarkdown.blocks(text).enumerated()), id: \.offset) { _, block in
                view(block)
            }
        }
    }

    @ViewBuilder
    private func view(_ block: MarkdownBlock) -> some View {
        switch block {
        case .paragraph(let s):
            line(s)
        case .heading(let level, let s):
            Text(ChatMarkdown.inline(s))
                .font(level <= 2 ? .system(.title3, design: .rounded, weight: .bold) : Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
        case .list(let ordered, let items, let start):
            VStack(alignment: .leading, spacing: Theme.Spacing.xs + 2) {
                ForEach(Array(items.enumerated()), id: \.offset) { n, item in
                    HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                        Text(ordered ? "\(n + start)." : "•")
                            .font(Theme.Typography.body.monospacedDigit())
                            .foregroundColor(Theme.Colors.secondaryText)
                        line(item)
                    }
                }
            }
        case .quote(let s):
            HStack(spacing: Theme.Spacing.sm) {
                RoundedRectangle(cornerRadius: 2).fill(Theme.Colors.surface).frame(width: 3)
                line(s).foregroundColor(Theme.Colors.secondaryText)
            }
            .fixedSize(horizontal: false, vertical: true)
        case .code(let language, let body):
            CodeBlock(language: language, code: body)
        case .table(let header, let rows):
            MarkdownTable(header: header, rows: rows)
        case .rule:
            Rectangle().fill(Theme.Colors.surface).frame(height: 1)
        }
    }

    private func line(_ s: String) -> some View {
        Text(ChatMarkdown.inline(s))
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.primaryText)
            .lineSpacing(3)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A table from a reply: it scrolls sideways when wider than the screen, text keeps its size.
private struct MarkdownTable: View {
    let header: [String]
    let rows: [[String]]

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Grid(alignment: .leading, horizontalSpacing: Theme.Spacing.lg, verticalSpacing: Theme.Spacing.sm) {
                GridRow {
                    ForEach(Array(header.enumerated()), id: \.offset) { _, cell in
                        Text(ChatMarkdown.inline(cell)).font(Theme.Typography.callout.weight(.semibold))
                            .foregroundColor(Theme.Colors.secondaryText)
                    }
                }
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    Divider().overlay(Theme.Colors.surface)
                    GridRow {
                        ForEach(Array(row.enumerated()), id: \.offset) { _, cell in
                            Text(ChatMarkdown.inline(cell)).font(Theme.Typography.subheadline)
                                .foregroundColor(Theme.Colors.primaryText)
                        }
                    }
                }
            }
            .padding(Theme.Spacing.md)
        }
        .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
            .fill(Theme.Colors.card))
    }
}

/// Code from a reply: its language, a copy button, long lines scroll sideways, long code folds.
/// Always left to right, also inside an Arabic reply.
private struct CodeBlock: View {
    let language: String
    let code: String
    @State private var open = false
    private static let foldAfter = 14

    private var lines: [Substring] { code.split(separator: "\n", omittingEmptySubsequences: false) }

    var body: some View {
        let lang = LanguageManager.shared
        let folds = lines.count > Self.foldAfter
        let shown = folds && !open ? lines.prefix(Self.foldAfter).joined(separator: "\n") : code
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(language.isEmpty ? "code" : language)
                    .font(.system(.caption, design: .monospaced))
                    .foregroundColor(Theme.Colors.secondaryText)
                Spacer()
                Button {
                    UIPasteboard.general.string = code
                    Haptics.play(.success)
                } label: {
                    Label(lang.s("chat.copy"), systemImage: "doc.on.doc")
                        .font(Theme.Typography.caption)
                        .frame(minHeight: 36)
                }
                .foregroundColor(Theme.Colors.secondaryText)
                .accessibilityLabel(lang.s("chat.code.copy"))
            }
            .padding(.horizontal, Theme.Spacing.md)
            .background(Theme.Colors.card)

            ScrollView(.horizontal, showsIndicators: false) {
                Text(CodeColors.paint(shown))
                    .font(.system(.footnote, design: .monospaced))
                    .lineSpacing(2)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: true, vertical: true)
                    .padding(Theme.Spacing.md)
            }

            if folds {
                Button {
                    withAnimation(.easeInOut(duration: 0.2).reduced) { open.toggle() }
                } label: {
                    Text(open ? lang.s("chat.code.showLess")
                              : String(format: lang.s("chat.code.showAll"), "\(lines.count)"))
                        .font(Theme.Typography.caption.weight(.semibold))
                        .frame(maxWidth: .infinity, minHeight: 36)
                }
                .foregroundColor(Theme.Colors.accentSoft)
                .overlay(alignment: .top) { Rectangle().fill(Theme.Colors.surface).frame(height: 1) }
            }
        }
        .background(Color(light: 0xF2F5F9, dark: 0x060B12))
        .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
            .stroke(Theme.Colors.hairline, lineWidth: 1))
        .environment(\.layoutDirection, .leftToRight)
    }
}

/// A light colouring of code that needs no language: comments, strings, numbers, common words.
enum CodeColors {
    private static let keywords = [
        "func", "def", "class", "struct", "enum", "let", "var", "const", "return", "if", "else",
        "for", "while", "in", "import", "from", "static", "void", "int", "float", "bool",
        "true", "false", "nil", "null", "None", "True", "False", "async", "await", "try", "catch",
        "switch", "case", "break", "continue", "public", "private", "self", "this", "new",
    ].joined(separator: "|")

    private static let rules: [(NSRegularExpression?, Color)] = [
        (try? NSRegularExpression(pattern: #"\b(\d+(\.\d+)?)\b"#), Color(light: 0xB4541A, dark: 0xF78C6C)),
        (try? NSRegularExpression(pattern: #"\b("# + keywords + #")\b"#),
         Color(light: 0x7C3AED, dark: 0xC792EA)),
        (try? NSRegularExpression(pattern: #""(\\.|[^"\\])*"|'(\\.|[^'\\])*'"#),
         Color(light: 0x2F7D32, dark: 0xC3E88D)),
        (try? NSRegularExpression(pattern: #"(//|#)[^\n]*"#), Color(light: 0x6B7C8C, dark: 0x6B8094)),
    ]

    static func paint(_ code: String) -> AttributedString {
        var shown = AttributedString(code)
        let whole = NSRange(code.startIndex..., in: code)
        // Later rules win: a number inside a comment is the comment's colour.
        for (rule, color) in rules {
            for m in rule?.matches(in: code, range: whole) ?? [] {
                guard let r = Range(m.range, in: code),
                      let lower = AttributedString.Index(r.lowerBound, within: shown),
                      let upper = AttributedString.Index(r.upperBound, within: shown) else { continue }
                shown[lower..<upper].foregroundColor = color
            }
        }
        return shown
    }
}
