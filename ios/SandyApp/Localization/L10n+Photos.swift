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
            "saveFailed":   .text("ما قدرت أحفظها ع التلفون. شوف إذا سامحلي أضيف صور من الإعدادات."),

            // المجموعات: صور مع بعض، إلها قصة
            "groups":       .text("مجموعات"),
            "groupNew":     .text("مجموعة جديدة"),
            "groupEdit":    .text("عدّل المجموعة"),
            "groupDelete":  .text("احذف المجموعة"),
            "groupDeleteAsk": .text("تحذف هالمجموعة؟"),
            "groupDeleteNote": .text("الصور بتضل بالألبوم، بس القصة والربط بينهم بيروحوا."),
            "groupCount":   .text("صور: %@"),
            "groupTitle":   .text("اسمها"),
            "groupTitlePlaceholder": .text("مثلاً: مؤتمر عمّان"),
            "groupKind":    .text("شو هي (اختياري)"),
            "groupKindPlaceholder": .text("رحلة، مكان، مناسبة، شخص، مشروع…"),
            "groupStory":   .text("القصة (اختياري)"),
            "groupStoryPlaceholder": .text("احكي شو صار، وساندي بتتذكره."),
            "groupPeople":  .text("مين فيها (اختياري)"),
            "groupPeoplePlaceholder": .text("أسماء، بينها فاصلة"),
            "groupPlace":   .text("وين (اختياري)"),
            "groupPlacePlaceholder": .text("مثلاً: عمّان"),
            "groupDate":    .text("إمتى (اختياري)"),
            "groupDatePlaceholder": .text("مثلاً: ١٢ كانون الأول"),
            "groupPhotos":  .text("الصور فيها (%@)"),
            "errorGroup":   .text("ما قدرت أحفظ المجموعة. جرّب كمان مرة."),
            "errorGroupDelete": .text("ما قدرت أحذف المجموعة. جرّب كمان مرة."),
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
            "saveFailed":   .text("Couldn't save it to your phone. Check in Settings that I may add photos."),

            // groups: photos that belong together, with a story
            "groups":       .text("Groups"),
            "groupNew":     .text("New group"),
            "groupEdit":    .text("Edit group"),
            "groupDelete":  .text("Delete group"),
            "groupDeleteAsk": .text("Delete this group?"),
            "groupDeleteNote": .text("The photos stay in the album; only the story and the link between them go."),
            "groupCount":   .text("Photos: %@"),
            "groupTitle":   .text("Name"),
            "groupTitlePlaceholder": .text("e.g. Amman conference"),
            "groupKind":    .text("What it is (optional)"),
            "groupKindPlaceholder": .text("trip, place, event, person, project…"),
            "groupStory":   .text("The story (optional)"),
            "groupStoryPlaceholder": .text("Tell what happened, and Sandy remembers it."),
            "groupPeople":  .text("Who's in it (optional)"),
            "groupPeoplePlaceholder": .text("Names, with commas"),
            "groupPlace":   .text("Where (optional)"),
            "groupPlacePlaceholder": .text("e.g. Amman"),
            "groupDate":    .text("When (optional)"),
            "groupDatePlaceholder": .text("e.g. 12 December"),
            "groupPhotos":  .text("Photos in it (%@)"),
            "errorGroup":   .text("Couldn't save the group. Try again."),
            "errorGroupDelete": .text("Couldn't delete the group. Try again."),
        ]
    )
}
