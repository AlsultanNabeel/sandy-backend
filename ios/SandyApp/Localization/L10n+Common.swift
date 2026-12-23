import Foundation

// Namespace: common — shared button labels & generic UI strings used everywhere.
// Mirrors the web dict/common.js (kept flat). FILLED.
//
// Usage:  Text(lang.s("common.cancel"))
enum L10nCommon {
    static let ns = "common"

    static let table = L10nTable(
        ar: [
            "listSeparator": .text("، "),
            "sandy": .text("ساندي"),
            "cancel":  .text("إلغاء"),
            "save":    .text("احفظ"),
            "delete":  .text("حذف"),
            "done":    .text("تم"),
            "close": .text("سكّر"),
            "clear": .text("امسح"),
            "retry":   .text("جرّب كمان مرة"),
            "language": .text("اللغة"),
            "offlineBanner": .text("بدون إنترنت، هاي آخر نسخة"),
        ],
        en: [
            "listSeparator": .text(", "),
            "sandy": .text("Sandy"),
            "cancel":  .text("Cancel"),
            "save":    .text("Save"),
            "delete":  .text("Delete"),
            "done":    .text("Done"),
            "close": .text("Close"),
            "clear": .text("Clear"),
            "retry":   .text("Retry"),
            "language": .text("Language"),
            "offlineBanner": .text("Offline, this is the last saved copy"),
        ]
    )
}
