import Foundation

// Namespace: hub — «بانتظارك» on Today (Features/Hub/): what came in, what is drafted and what
// waits for his answer.
enum L10nHub {
    static let ns = "hub"

    static let table = L10nTable(
        ar: [
            "title": .text("بانتظارك"),
            "more": .text("كمان %@"),
            "inChat": .text("كمّل بالشات"),
            "openTask": .text("افتح المهمة"),
            "timeLeft": .text("باقي دقيقة|باقي دقيقتين|باقي %@ دقايق|باقي %@ دقيقة"),
            "confirm": .text("متأكد؟"),
            "action.yes": .text("اه"),
            "action.no": .text("لا"),
            "action.activate": .text("فعّليها"),
            "action.delete": .text("احذفها"),
            "action.accept": .text("اه، اعمليها"),
            "action.refuse": .text("لا"),
            "loadFailed": .text("ما قدرت أجيب اللي بستناك هلأ، جرّب كمان شوي"),
            "actFailed": .text("ما زبطت، جرّب كمان مرة"),
        ],
        en: [
            "title": .text("Waiting for you"),
            "more": .text("%@ more"),
            "inChat": .text("Go on in the chat"),
            "openTask": .text("Open the task"),
            "timeLeft": .text("%@ min left"),
            "confirm": .text("Are you sure?"),
            "action.yes": .text("Yes"),
            "action.no": .text("No"),
            "action.activate": .text("Turn on"),
            "action.delete": .text("Delete"),
            "action.accept": .text("Yes, do it"),
            "action.refuse": .text("No"),
            "loadFailed": .text("Couldn't get what's waiting for you right now, try again in a bit"),
            "actFailed": .text("That didn't work, try again"),
        ]
    )
}
