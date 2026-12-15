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

            // الصورة مفتوحة
            "ask":          .text("اسأل ساندي"),
            "askPrefill":   .text("بخصوص صورة «%@» بالألبوم: "),
            "edit":         .text("عدّل"),
            "editTitle":    .text("عدّل الصورة"),
            "editName":     .text("اسم الصورة"),
            "editAlbum":    .text("الألبوم"),
            "editAlbumNote": .text("فضّيه إذا بدك تطلّعها من الألبوم."),
            "errorChange":  .text("ما قدرت أعدّل الصورة. جرّب كمان مرة."),
            "deleteAsk":    .text("تحذف هالصورة؟"),
            "deleteNote":   .text("بتنحذف من الألبوم ومن عند ساندي، وما بترجع."),
            "added":        .text("انضافت %@"),
            "share":        .text("شارك"),
            "saveToPhone":  .text("احفظها ع التلفون"),
            "savedToPhone": .text("انحفظت ع التلفون"),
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

            // photo open
            "ask":          .text("Ask Sandy"),
            "askPrefill":   .text("About the photo «%@» in my album: "),
            "edit":         .text("Edit"),
            "editTitle":    .text("Edit photo"),
            "editName":     .text("Photo name"),
            "editAlbum":    .text("Album"),
            "editAlbumNote": .text("Leave it empty to take it out of its album."),
            "errorChange":  .text("Couldn't change the photo. Try again."),
            "deleteAsk":    .text("Delete this photo?"),
            "deleteNote":   .text("It goes from the album and from Sandy, and can't be brought back."),
            "added":        .text("Added %@"),
            "share":        .text("Share"),
            "saveToPhone":  .text("Save to phone"),
            "savedToPhone": .text("Saved to phone"),
        ]
    )
}
