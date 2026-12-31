import SwiftUI

/// What a row, a tile or a shortcut is, as a picture: a symbol, always in outline, or her own head
/// where it is about her robot.
struct RowIcon: View {
    static let her = "sandy"
    let name: String
    let size: CGFloat

    var body: some View {
        Group {
            if name == Self.her { SandyMark(width: size * 1.2) } else {
                Image(systemName: name.hasSuffix(".fill") ? String(name.dropLast(5)) : name).symbol(size)
            }
        }
        .accessibilityHidden(true)
    }
}
