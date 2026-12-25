import Foundation

// Namespace: usage — his month's allowance, and the owner's list of everyone's (Features/Usage/).
enum L10nUsage {
    static let ns = "usage"

    static let table = L10nTable(
        ar: [
            "title": .text("رصيدي الشهري"),
            "used": .text("استعملت %@ من رصيدك لهالشهر"),
            "noLimit": .text("رصيدك مفتوح"),
            "renews": .text("بيرجع كامل يوم %@"),
            "wentOn": .text("على شو راح"),
            "ok.note": .text("كل إشي بتعمله ساندي إلك بياخد من هالرصيد."),
            "near.note": .text("قرّب يخلص. لو خلص بتضل ساندي معك بالحكي والتذكيرات والأجهزة."),
            "over.note": .text("خلص لهالشهر. ساندي معك بالحكي والتذكيرات والأجهزة، والبحث والصور والمتصفح والخدمات الموصولة بيرجعوا أول الشهر."),
            "unlimited.note": .text("ما عليك حد هالشهر."),
            "kind.chat": .text("الشات"),
            "kind.voice": .text("المكالمات والصوت"),
            "kind.search": .text("البحث"),
            "kind.images": .text("الصور"),
            "kind.browser": .text("المتصفح"),
            "kind.background": .text("شغل بالخلفية"),
            "loadFailed": .text("ما قدرت أجيب رصيدك هلّق، جرّب كمان شوي."),
            "saveFailed": .text("ما تغيّر الحد، جرّب كمان مرة."),
            "owner.title": .text("حد كل مستخدم لهالشهر"),
            "owner.note": .text("اكبس عالحد لتغيّره. بيمشي على طول."),
            "owner.limit": .text("الحد %@"),
            "owner.none": .text("بلا حد"),
            "owner.default": .text("الحد العادي"),
            "owner.change": .text("غيّر الحد"),
        ],
        en: [
            "title": .text("My monthly allowance"),
            "used": .text("You've used %@ of this month's allowance"),
            "noLimit": .text("Your allowance has no limit"),
            "renews": .text("Full again on %@"),
            "wentOn": .text("What it went on"),
            "ok.note": .text("Everything Sandy does for you draws on this allowance."),
            "near.note": .text("It's nearly used. If it runs out, Sandy still talks, reminds you and runs your devices."),
            "over.note": .text("It's used for this month. Sandy still talks, reminds you and runs your devices; search, pictures, the browser and your connected services come back on the first."),
            "unlimited.note": .text("There's no limit on you this month."),
            "kind.chat": .text("Chat"),
            "kind.voice": .text("Calls and voice"),
            "kind.search": .text("Search"),
            "kind.images": .text("Pictures"),
            "kind.browser": .text("Browser"),
            "kind.background": .text("Background work"),
            "loadFailed": .text("Couldn't load your allowance right now, try again in a bit."),
            "saveFailed": .text("The limit didn't change, try again."),
            "owner.title": .text("Each user's limit this month"),
            "owner.note": .text("Tap a limit to change it. It takes effect at once."),
            "owner.limit": .text("Limit %@"),
            "owner.none": .text("No limit"),
            "owner.default": .text("The usual limit"),
            "owner.change": .text("Change the limit"),
        ]
    )
}
