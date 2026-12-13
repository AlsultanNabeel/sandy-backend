import Foundation

// Namespace: hub — one place for what came in, what is drafted and what waits for his answer
// (Features/Hub/), with its bell on Today.
enum L10nHub {
    static let ns = "hub"

    static let table = L10nTable(
        ar: [
            "title": .text("المركز"),
            "bellCount": .text("%@ بستنّوك"),
            "empty": .text("ولا شي بستنّاك هلأ."),
            "emptyHint": .text("هون بتطلع الأسئلة اللي بتستنى جوابك، واللي وصل من مهامي، والمسودات قبل ما أبعتها."),
            "waiting": .text("بستنّى جوابك"),
            "results": .text("وصل"),
            "drafts": .text("مسودات"),
            "timeLeft": .text("باقي %@ دقيقة"),
            "confirm": .text("متأكد؟"),
            "action.yes": .text("اه"),
            "action.no": .text("لا"),
            "action.open": .text("افتح"),
            "action.seen": .text("شفته"),
            "action.activate": .text("فعّليها"),
            "action.delete": .text("احذفها"),
            "action.accept": .text("اه، اعمليها"),
            "action.refuse": .text("لا"),
            "loadFailed": .text("ما قدرت أجيب المركز هلأ، جرّب كمان شوي"),
            "actFailed": .text("ما زبطت، جرّب كمان مرة"),
        ],
        en: [
            "title": .text("Hub"),
            "bellCount": .text("%@ waiting"),
            "empty": .text("Nothing waiting for you right now."),
            "emptyHint": .text("Questions waiting for your answer, what my tasks found, and drafts before they go out show up here."),
            "waiting": .text("Waiting for your answer"),
            "results": .text("Came in"),
            "drafts": .text("Drafts"),
            "timeLeft": .text("%@ min left"),
            "confirm": .text("Are you sure?"),
            "action.yes": .text("Yes"),
            "action.no": .text("No"),
            "action.open": .text("Open"),
            "action.seen": .text("Seen"),
            "action.activate": .text("Turn on"),
            "action.delete": .text("Delete"),
            "action.accept": .text("Yes, do it"),
            "action.refuse": .text("No"),
            "loadFailed": .text("Couldn't get the hub right now, try again in a bit"),
            "actFailed": .text("That didn't work, try again"),
        ]
    )
}
