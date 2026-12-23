import Foundation

// Namespace: radio — the bar over the tabs while a station plays on the phone
// (Features/Radio/RadioBar), its lines, and the owner's health page in Developer.
enum L10nRadio {
    static let ns = "radio"

    static func s(_ key: String) -> String { translate(AppLocale.lang, "\(ns).\(key)") }

    static let table = L10nTable(
        ar: [
            "stop": .text("وقّفي"),
            "next": .text("غيّري"),
            "sleepLeft": .text("بتطفى بعد %@ د"),
            "switched": .text("المحطة وقفت، جرّبت غيرها"),
            "actFailed": .text("ما زبطت، جرّب كمان مرة"),
            "health": .text("صحة الراديو"),
            "check": .text("افحصي هلأ"),
            "checking": .text("بفحص، ارجع بعد دقيقة"),
            "ok": .text("شغّالة"),
            "dead": .text("ما ردّت"),
            "unchecked": .text("ما انفحصت"),
            "benched": .text("موقّفة"),
            "backup": .text("البديلة"),
            "fails": .text("مرة|مرتين ورا بعض|%@ مرات ورا بعض|%@ مرة ورا بعض"),
            "phoneDead": .text("ماتت عالجوال %@"),
            "loadFailed": .text("ما قدرت أجيب صحة الراديو هلأ"),
        ],
        en: [
            "stop": .text("Stop"),
            "next": .text("Change"),
            "sleepLeft": .text("Off in %@ min"),
            "switched": .text("That station stopped, trying another"),
            "actFailed": .text("That didn't work, try again"),
            "health": .text("Radio health"),
            "check": .text("Check now"),
            "checking": .text("Checking, come back in a minute"),
            "ok": .text("Playing"),
            "dead": .text("No answer"),
            "unchecked": .text("Not checked"),
            "benched": .text("Benched"),
            "backup": .text("Backup"),
            "fails": .text("%@ in a row"),
            "phoneDead": .text("Died on the phone %@"),
            "loadFailed": .text("Couldn't get the radio's health right now"),
        ]
    )
}
