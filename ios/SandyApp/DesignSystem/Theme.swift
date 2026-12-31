import SwiftUI

/// Sandy's identity in one place: every colour, letter and corner the app, its widgets and the
/// share sheet draw with. All of it is one hue, taken from her own body and home, on her dark
/// home: there is no light version (`BRAND.md`). Compiled into the three targets, so it holds
/// values only and leans on nothing of the app.
enum Theme {

    enum Colors {
        // Grounds, from her home up.
        /// Behind every screen.
        static let home = Color(hex: 0x020A1B)
        /// Cards, fields and sheets.
        static let surface1 = Color(hex: 0x04153A)
        /// Second buttons, his own messages, the empty part of a line.
        static let surface2 = Color(hex: 0x0A2660)
        /// The deep of her face: the light behind her on a stage.
        static let deep = Color(hex: 0x02379C)

        // Her body and her light.
        /// The one main button of a screen, and what is switched on.
        static let body = Color(hex: 0x1368D5)
        /// Where the main button's fill ends; her eyes on it read at 6.2:1.
        static let bodyEnd = Color(hex: 0x0F5BC0)
        /// The inside of her rim: light in her mark.
        static let light = Color(hex: 0x2BA0FB)
        /// Lines that fill (progress, a chart's best).
        static let rim = Color(hex: 0x43BAFE)
        /// Icons, links and small numbers.
        static let ice = Color(hex: 0x8FDBFD)

        // Words.
        /// Titles, and words on her body's blue.
        static let eye = Color(hex: 0xF2FEFF)
        static let text = Color(hex: 0xE2F3FC)
        static let quiet = Color(hex: 0x96B2D2)
        /// The one colour that is not hers: something needs care. Never decoration.
        static let warning = Color(hex: 0xFFB648)

        /// The bar with the four tabs.
        static let bar = Color(hex: 0x031029)
        /// Hairlines between the rows of a card.
        static let line = ice.opacity(0.12)
        /// Over a row while a finger is on it.
        static let pressed = ice.opacity(0.10)

        /// The fill of the main button.
        static let bodyFill = LinearGradient(colors: [body, bodyEnd], startPoint: .top, endPoint: .bottom)
        /// The fill of a line that fills.
        static let lineFill = LinearGradient(colors: [body, rim], startPoint: .leading, endPoint: .trailing)
    }

    /// Readex Pro, Arabic and Latin drawn together (SIL Open Font License 1.1, its text ships
    /// beside the files in `Resources/Fonts`). Four sizes for words, one for the tabs and one for the
    /// number a screen is about; each follows the text size.
    enum Typography {
        /// The names inside the files, which is how the system finds them.
        enum Face: String, CaseIterable {
            case regular = "ReadexPro-Regular"
            case medium = "ReadexPro-Medium"
            case semibold = "ReadexPro-SemiBold"
            case bold = "ReadexPro-Bold"
        }

        static func font(_ size: CGFloat, _ face: Face = .regular, relativeTo style: Font.TextStyle = .body) -> Font {
            .custom(face.rawValue, size: size, relativeTo: style)
        }

        /// The one large number of a screen.
        static let number = font(56, .bold, relativeTo: .largeTitle)
        static let title = font(30, .bold, relativeTo: .largeTitle)
        /// The name over a group, a sheet's title, her line on Today, a number among others.
        static let heading = font(20, .semibold, relativeTo: .title3)
        static let body = font(17)
        static let strong = font(17, .semibold)
        static let quiet = font(15, relativeTo: .subheadline)
        static let label = font(15, .semibold, relativeTo: .subheadline)
    }

    enum Corner {
        static let small: CGFloat = 8
        /// A picture or a digit among others.
        static let tile: CGFloat = 16
        /// Buttons and fields: round ends, like her arms.
        static let round: CGFloat = 26
        static let card: CGFloat = 20
        static let sheet: CGFloat = 32
    }
}

extension Color {
    /// 0xRRGGBB.
    init(hex: UInt32) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255,
                  blue: Double(hex & 0xFF) / 255)
    }
}
