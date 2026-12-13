import Foundation

// Namespace: photos — the Album tool screen (saved photos with smart tags). Real
// photos from /api/photos; bytes streamed per-photo from /api/photos/<id>/file.
// Albums are tags in the flat schema. Decoupled from Telegram — upload is base64.
enum L10nPhotos {
    static let ns = "photos"

    static let table = L10nTable(
        ar: [
            "title":        .text("الألبوم"),
            "intro":        .text("صورك المحفوظة عند ساندي. بتوصفها وبتوسمها لحالها عشان تلاقيها بسهولة."),
            "empty":        .text("لسا ما في صور محفوظة. ضيف أول صورة."),
            "errorLoad":    .text("ما قدرت أجيب الصور. اسحب لتحت وجرّب كمان مرة."),
            "errorAdd":     .text("ما قدرت أحفظ الصورة. جرّب كمان مرة."),
            "errorPick":    .text("ما قدرت أفتح هالصورة. لو هي على آي كلاود، تأكد من النت وجرّب كمان مرة."),
            "errorDelete":  .text("ما قدرت أحذف الصورة. جرّب كمان مرة."),

            // أزرار وإجراءات
            "add":          .text("إضافة صورة"),
            "delete":       .text("حذف"),
            "searchPlaceholder": .text("دوّر عن صورة بالوصف أو الوسم…"),
            "allAlbums":    .text("الكل"),

            // ورقة الإضافة
            "addTitle":     .text("صورة جديدة"),
            "pick":         .text("اختار صورة"),
            "pickAgain":    .text("اختار صورة تانية"),
            "namePrompt":   .text("سمِّ الصورة (اختياري)"),
            "namePlaceholder": .text("مثلاً: رحلة العقبة"),
            "albumPrompt":  .text("ألبوم (اختياري)"),
            "albumPlaceholder": .text("مثلاً: عائلة، سفر، شغل…"),
            "save":         .text("احفظها"),
        ],
        en: [
            "title":        .text("Album"),
            "intro":        .text("Your photos saved with Sandy. She captions and tags them so you find them easily."),
            "empty":        .text("No saved photos yet. Add your first one."),
            "errorLoad":    .text("Couldn't load your photos. Pull to refresh."),
            "errorAdd":     .text("Couldn't save the photo. Try again."),
            "errorPick":    .text("Couldn't open that photo. If it's in iCloud, check your connection and try again."),
            "errorDelete":  .text("Couldn't delete the photo. Try again."),

            // buttons & actions
            "add":          .text("Add photo"),
            "delete":       .text("Delete"),
            "searchPlaceholder": .text("Search photos by caption or tag…"),
            "allAlbums":    .text("All"),

            // add sheet
            "addTitle":     .text("New photo"),
            "pick":         .text("Pick a photo"),
            "pickAgain":    .text("Pick another"),
            "namePrompt":   .text("Name it (optional)"),
            "namePlaceholder": .text("e.g. Aqaba trip"),
            "albumPrompt":  .text("Album (optional)"),
            "albumPlaceholder": .text("e.g. family, travel, work…"),
            "save":         .text("Save it"),
        ]
    )
}
