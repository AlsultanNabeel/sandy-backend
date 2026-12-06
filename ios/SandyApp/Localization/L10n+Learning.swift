import Foundation

// Namespace: learning — his rules and what Sandy offers to do on her own (Features/Learning/).
enum L10nLearning {
    static let ns = "learning"

    static let table = L10nTable(
        ar: [
            "rulesTitle": .text("القواعد"),
            "rulesEmpty": .text("لما تقلّي «قصّري» أو «بلا إيموجي»، بحفظها هون بعد ما توافق."),
            "rulesCount": .text("%@ من %@ قاعدة"),
            "on": .text("شغّالة"),
            "add": .text("قاعدة جديدة"),
            "addTitle": .text("قاعدة جديدة"),
            "editTitle": .text("عدّل القاعدة"),
            "placeholder": .text("مثلاً: ردودك أقصر، جملتين بالكتير"),
            "ruleNote": .text("ساندي بتمشي عليها بكل رد، بالعربي والإنجليزي. طلبك بالرسالة بيغلبها."),
            "remove": .text("احذفها"),
            "removeAsk": .text("أنسى هالقاعدة؟"),
            "save": .text("احفظ"),
            "cancel": .text("إلغاء"),
            "suggestionsTitle": .text("اقتراحات"),
            "suggestionsEmpty": .text("لما ألاحظ إنك بتطلب نفس الإشي كذا مرة، باقترح أعمله لحالي، وبتلاقيه هون."),
            "today": .text("انعرض اليوم %@ من %@"),
            "doIt": .text("اعمليها"),
            "no": .text("لأ"),
            "never": .text("ولا مرة"),
            "accepted": .text("انعملت"),
            "unwanted": .text("ما بدّي"),
            "loadFailed": .text("ما قدرت أجيبها هلّق، جرّب كمان شوي."),
            "saveFailed": .text("ما زبطت هلّق، جرّب كمان شوي."),
        ],
        en: [
            "rulesTitle": .text("Rules"),
            "rulesEmpty": .text("When you tell me «shorter» or «no emojis», I keep it here once you say yes."),
            "rulesCount": .text("%@ of %@ rules"),
            "on": .text("On"),
            "add": .text("New rule"),
            "addTitle": .text("New rule"),
            "editTitle": .text("Edit rule"),
            "placeholder": .text("e.g. Shorter replies, two sentences at most"),
            "ruleNote": .text("Sandy goes by it in every reply, in Arabic and English. What you ask in a message wins over it."),
            "remove": .text("Remove"),
            "removeAsk": .text("Forget this rule?"),
            "save": .text("Save"),
            "cancel": .text("Cancel"),
            "suggestionsTitle": .text("Suggestions"),
            "suggestionsEmpty": .text("When I notice you ask for the same thing again and again, I'll offer to do it on my own, and you'll find it here."),
            "today": .text("Offered today: %@ of %@"),
            "doIt": .text("Do it"),
            "no": .text("No"),
            "never": .text("Never"),
            "accepted": .text("Set up"),
            "unwanted": .text("Not wanted"),
            "loadFailed": .text("Couldn't load these right now, try again in a bit."),
            "saveFailed": .text("That didn't work right now, try again in a bit."),
        ]
    )
}
