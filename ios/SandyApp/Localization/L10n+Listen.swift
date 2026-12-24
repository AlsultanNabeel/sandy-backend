import Foundation

// Namespace: listen — his listening sessions (Features/Listen/), what Sandy heard while silent.
enum L10nListen {
    static let ns = "listen"

    static let table = L10nTable(
        ar: [
            "title": .text("جلسات الاستماع"),
            "empty": .text("ما في جلسات. بمكالمة مع ساندي قول «اسمعي وانتي ساكتة» وبتكتب اللي بينقال."),
            "kept": .text("الجلسة بتنمسح بعد ٣٠ يوم من نهايتها، إلا إذا حفظتها كملاحظة."),
            "untitled": .text("جلسة استماع"),
            "fromRobot": .text("من الروبوت"),
            "fromPhone": .text("من التلفون"),
            "saved": .text("محفوظة"),
            "points": .text("أهم النقاط"),
            "tasks": .text("مهام مقترحة"),
            "addOne": .text("ضيفها"),
            "addAll": .text("ضيف كل المهام"),
            "save": .text("احفظها كملاحظة"),
            "discard": .text("امسحها"),
            "discardAsk": .text("أمسح الجلسة وكل الكلام اللي فيها؟ ما بترجع."),
            "showWords": .text("شو انقال"),
            "hideWords": .text("خبّي الكلام"),
            "loadFailed": .text("ما قدرت أجيب الجلسات هلأ، جرّب كمان شوي"),
            "actionFailed": .text("ما زبط، جرّب كمان مرة"),
        ],
        en: [
            "title": .text("Listening sessions"),
            "empty": .text("No sessions yet. On a call with Sandy, say «listen quietly» and she'll write down what's said."),
            "kept": .text("A session is deleted 30 days after it ends, unless you save it as a note."),
            "untitled": .text("Listening session"),
            "fromRobot": .text("From the robot"),
            "fromPhone": .text("From the phone"),
            "saved": .text("Saved"),
            "points": .text("Key points"),
            "tasks": .text("Suggested tasks"),
            "addOne": .text("Add"),
            "addAll": .text("Add all tasks"),
            "save": .text("Save as a note"),
            "discard": .text("Delete it"),
            "discardAsk": .text("Delete the session and everything said in it? It can't come back."),
            "showWords": .text("What was said"),
            "hideWords": .text("Hide the words"),
            "loadFailed": .text("Couldn't load the sessions right now, try again in a bit"),
            "actionFailed": .text("That didn't work, try again"),
        ]
    )
}
