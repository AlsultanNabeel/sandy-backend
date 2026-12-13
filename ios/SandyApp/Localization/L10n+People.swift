import Foundation

// Namespace: people — the people he talks about, as Sandy keeps them (Features/People/).
enum L10nPeople {
    static let ns = "people"

    static let table = L10nTable(
        ar: [
            "title": .text("ناسي"),
            "empty": .text("لسا ما في حدا. احكي لساندي عن ناسك («أخوي أحمد صار مدير») وبتتذكّرهم."),
            "count": .text("%@ من %@"),
            "add": .text("زيد حدا"),
            "addTitle": .text("حدا جديد"),
            "editTitle": .text("عنه"),
            "name": .text("الاسم"),
            "relation": .text("شو بيكون إلك"),
            "work": .text("شغله"),
            "notes": .text("ملاحظات"),
            "addNote": .text("زيد ملاحظة"),
            "lastTalked": .text("آخر حديث عنه"),
            "save": .text("احفظ"),
            "cancel": .text("إلغاء"),
            "remove": .text("انساه"),
            "removeAsk": .text("ساندي بتنسى هالشخص وكل اللي بتعرفه عنه؟"),
            "loadFailed": .text("ما قدرت أجيب ناسك هلأ، جرّب كمان شوي"),
            "saveFailed": .text("ما انحفظ، جرّب كمان مرة"),
        ],
        en: [
            "title": .text("My people"),
            "empty": .text("No one yet. Tell Sandy about your people («my brother Ahmad is a manager now») and she'll remember."),
            "count": .text("%@ of %@"),
            "add": .text("Add someone"),
            "addTitle": .text("Someone new"),
            "editTitle": .text("About them"),
            "name": .text("Name"),
            "relation": .text("Who they are to you"),
            "work": .text("Their work"),
            "notes": .text("Notes"),
            "addNote": .text("Add a note"),
            "lastTalked": .text("Last talked about"),
            "save": .text("Save"),
            "cancel": .text("Cancel"),
            "remove": .text("Forget"),
            "removeAsk": .text("Sandy forgets this person and all she knows of them?"),
            "loadFailed": .text("Couldn't get your people right now, try again in a bit"),
            "saveFailed": .text("Not saved, try again"),
        ]
    )
}
