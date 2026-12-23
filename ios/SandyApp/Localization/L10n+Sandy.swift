import Foundation

// Namespace: sandy — the Sandy tab (one chat: search and pictures are requests in it) and
// the call's own lines.
enum L10nSandy {
    static let ns = "sandy"

    static let table = L10nTable(
        ar: [
            "photos":      .text("الألبوم"),
            "callIdle":      .text("سكّرت المكالمة لأنه ما حدا حكى من فترة."),
            "callTimeLimit": .text("المكالمة وصلت أقصى مدة إلها. افتح وحدة جديدة لو بدك نكمّل."),
            "callMinutesExceeded": .text("خلصت دقايق الحكي لليوم. بترجع بكرا، أو رقّي اشتراكك."),
            "callUnavailable": .text("ساندي مش قادرة تحكي هلّق. جرّب كمان شوي."),
            "callRestart":   .text("ساندي عم تتحدّث هلّق. ارجع احكي معها بعد دقيقة."),
            "callBusy":      .text("في مكالمة مفتوحة مع ساندي من جهاز تاني. سكّرها وجرّب."),
            "callReplaced":  .text("المكالمة انتقلت لاتصال أجدد."),
            "serverBusy":    .text("ساندي مشغولة كتير هلّق. جرّب بعد دقيقة."),
            "listenIdleSaved": .text("ما في حكي من عشر دقايق، سكّرت وحفظت الملاحظة."),
        ],
        en: [
            "photos":      .text("Album"),
            "callIdle":      .text("The call ended because nobody spoke for a while."),
            "callTimeLimit": .text("The call reached its maximum length. Start a new one to carry on."),
            "callMinutesExceeded": .text("You've used today's talk minutes. They come back tomorrow, or upgrade your plan."),
            "callUnavailable": .text("Sandy can't talk right now. Try again in a bit."),
            "callRestart":   .text("Sandy is being updated. Call her again in a minute."),
            "callBusy":      .text("A call with Sandy is already open on another device. End it and try again."),
            "callReplaced":  .text("The call moved to a newer connection."),
            "serverBusy":    .text("Sandy is very busy right now. Try again in a minute."),
            "listenIdleSaved": .text("Nobody spoke for ten minutes, so I ended the call and saved the note."),
        ]
    )
}
