import Foundation

// Namespace: tabs — the bottom bar's names, and the titles of the screens that were tabs once
// (focus, robot, memory) and still use their `tabs.*` key as their own title.
enum L10nTabs {
    static let ns = "tabs"

    static let table = L10nTable(
        ar: [
            // الشريط السفلي.
            "today":    .text("اليوم"),
            "sandy":    .text("ساندي"),
            "life":     .text("حياتي"),
            "talk":     .text("احكي معي"),
            // عناوين شاشات الميزات (تُفتح من جوّا هَب أو من أرشيف البروفايل).
            "focus":    .text("تركيز"),
            "robot":    .text("الروبوت"),
            "memory":   .text("الذاكرة"),
        ],
        en: [
            "today":    .text("Today"),
            "sandy":    .text("Sandy"),
            "life":     .text("Life"),
            "talk":     .text("Talk to me"),
            "focus":    .text("Focus"),
            "robot":    .text("Robot"),
            "memory":   .text("Memory"),
        ]
    )
}
