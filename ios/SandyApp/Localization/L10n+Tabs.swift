import Foundation

// Namespace: tabs — the bottom bar's names, the call's button, and the titles of a few screens
// (focus, robot).
enum L10nTabs {
    static let ns = "tabs"

    static let table = L10nTable(
        ar: [
            "home": .text("البيت"),
            // الشريط السفلي.
            "today":    .text("اليوم"),
            "sandy":    .text("ساندي"),
            "life": .text("حياتي"),
            "talk": .text("احكي"),
            // عناوين شاشات الميزات (تُفتح من جوّا هَب أو من أرشيف البروفايل).
            "focus":    .text("تركيز"),
            "robot":    .text("الروبوت"),
        ],
        en: [
            "home": .text("Home"),
            "today":    .text("Today"),
            "sandy":    .text("Sandy"),
            "life": .text("My life"),
            "talk": .text("Talk"),
            "focus":    .text("Focus"),
            "robot":    .text("Robot"),
        ]
    )
}
