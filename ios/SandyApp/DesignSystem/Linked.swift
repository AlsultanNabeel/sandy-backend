import Foundation

/// Text with its links tappable: web addresses, and the app's own `sandy://` links Sandy hands
/// out in a reply (sign in to a site, watch «Sandy's browser»), which the app opens itself.
enum Linked {
    /// Made once: making one costs more than reading a line with it, and every line shown is read.
    private static let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue)
    private static let own = try? NSRegularExpression(pattern: #"sandy://[^\s«»"]+"#)

    static func text(_ plain: String) -> AttributedString {
        link(AttributedString(plain))
    }

    /// The bare addresses in `shown` made links. A part already a link (a Markdown link) is kept.
    static func link(_ shown: AttributedString) -> AttributedString {
        var shown = shown
        let plain = String(shown.characters)
        let whole = NSRange(plain.startIndex..., in: plain)
        var found: [(NSRange, URL)] = (detector?.matches(in: plain, range: whole) ?? [])
            .compactMap { m in m.url.map { (m.range, $0) } }
        for m in own?.matches(in: plain, range: whole) ?? [] {
            guard let range = Range(m.range, in: plain), let url = URL(string: String(plain[range])) else { continue }
            found.removeAll { NSIntersectionRange($0.0, m.range).length > 0 }
            found.append((m.range, url))
        }
        for (nsRange, url) in found {
            guard let range = Range(nsRange, in: plain) else { continue }
            // By character count: `plain` is a copy, so its indices don't index `shown`.
            let lower = shown.characters.index(shown.startIndex,
                                               offsetBy: plain.distance(from: plain.startIndex, to: range.lowerBound))
            let upper = shown.characters.index(lower, offsetBy: plain.distance(from: range.lowerBound,
                                                                                to: range.upperBound))
            guard !shown[lower..<upper].runs.contains(where: { $0.link != nil }) else { continue }
            shown[lower..<upper].link = url
        }
        return shown
    }
}
