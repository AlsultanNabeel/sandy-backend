import Foundation

// Namespace: update, for when the server no longer serves this version of the app
// (Features/Update/UpdateRequiredView, Core/Networking/APIClient, Services/GeminiLiveManager).
// Read off the main thread too, through `L10nUpdate.s`.
enum L10nUpdate {
    static let ns = "update"

    static func s(_ key: String) -> String { translate(AppLocale.lang, "\(ns).\(key)") }

    static let table = L10nTable(
        ar: [
            "title": .text("حدّث ساندي"),
            "body": .text("هاي النسخة من التطبيق صارت قديمة وما عادت تشتغل معي. حدّثها من TestFlight أو App Store، وارجعلي."),
            "retry": .text("حدّثت، جرّب كمان مرة"),
            "line": .text("نسخة التطبيق عندك قديمة. حدّثها وارجعلي."),
        ],
        en: [
            "title": .text("Update Sandy"),
            "body": .text("This version of the app is out of date and no longer works with me. Update it from TestFlight or the App Store, then come back."),
            "retry": .text("I updated, try again"),
            "line": .text("Your version of the app is out of date. Update it and come back."),
        ]
    )
}
