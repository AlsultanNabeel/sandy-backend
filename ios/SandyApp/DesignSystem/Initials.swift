import SwiftUI

/// A name's initials in a circle: one letter for an Arabic name (two would join into a word).
struct Initials: View {
    let name: String
    @Environment(\.dynamicTypeSize) private var typeSize

    static func of(_ name: String) -> String {
        let words = name.split(whereSeparator: \.isWhitespace)
        guard let first = words.first?.first else { return "" }
        let arabic = first.unicodeScalars.first.map { (0x0600...0x06FF).contains($0.value) } ?? false
        if arabic || words.count < 2 { return String(first) }
        return String(first) + (words[1].first.map(String.init) ?? "")
    }

    var body: some View {
        let side: CGFloat = typeSize.isAccessibilitySize ? 52 : 40
        Text(Self.of(name).uppercased())
            .scaledFont(15, weight: .semibold, design: .rounded)
            .foregroundColor(Theme.Kinds.people)
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .frame(width: side, height: side)
            .background(Circle().fill(Theme.Kinds.people.opacity(0.16)))
    }
}
