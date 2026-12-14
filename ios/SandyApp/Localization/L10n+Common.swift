import Foundation

// Namespace: common — shared button labels & generic UI strings used everywhere.
// Mirrors the web dict/common.js (kept flat). FILLED.
//
// Usage:  Text(lang.s("common.add"))
enum L10nCommon {
    static let ns = "common"

    static let table = L10nTable(
        ar: [
            "demoData": .text("بيانات تجريبية"),
            "listSeparator": .text("، "),
            "sandy": .text("ساندي"),
            "add":     .text("إضافة"),
            "cancel":  .text("إلغاء"),
            "save":    .text("احفظ"),
            "delete":  .text("حذف"),
            "edit":    .text("تعديل"),
            "done":    .text("تم"),
            "close": .text("سكّر"),
            "clear": .text("امسح"),
            "loading": .text("لحظة…"),
            "error":   .text("صار إشي غلط. جرّب كمان مرة."),
            "retry":   .text("جرّب كمان مرة"),
            "empty":   .text("لسا ما في إشي هون"),
            "language": .text("اللغة"),
            "offlineBanner": .text("بدون إنترنت، هاي آخر نسخة"),
        ],
        en: [
            "demoData": .text("Demo data"),
            "listSeparator": .text(", "),
            "sandy": .text("Sandy"),
            "add":     .text("Add"),
            "cancel":  .text("Cancel"),
            "save":    .text("Save"),
            "delete":  .text("Delete"),
            "edit":    .text("Edit"),
            "done":    .text("Done"),
            "close": .text("Close"),
            "clear": .text("Clear"),
            "loading": .text("Loading…"),
            "error":   .text("Something went wrong. Try again."),
            "retry":   .text("Retry"),
            "empty":   .text("Nothing here yet"),
            "language": .text("Language"),
            "offlineBanner": .text("Offline, this is the last saved copy"),
        ]
    )
}
