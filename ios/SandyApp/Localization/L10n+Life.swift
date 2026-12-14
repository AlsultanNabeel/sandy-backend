import Foundation

// Namespace: life: the My Life tab (its cards and the log). The rest comes from blocks.
enum L10nLife {
    static let ns = "life"

    static let table = L10nTable(
        ar: [
            "title": .text("حياتي"),
            "budget.limit": .text("ميزانية الشهر"),
            "budget.none": .text("بدون حد"),
            "budget.used": .text("صرفت %@ من %@"),
            "budget.where": .text("وين راحت المصاري"),
            "budget.empty": .text("لسا ما صرفت إشي هالشهر."),
            "budget.title": .text("ميزانية الشهر"),
            "budget.near": .text("صرفت %@ من %@ هالشهر، قرّبت توصل الحد."),
            "budget.over": .text("صرفت %@ وميزانيتك %@، تعدّيت الحد هالشهر."),
            "stat.spent": .text("صرفت هالشهر"),
            "lists": .text("القوائم والمشاريع"),
            "tablesPages": .text("الجداول والصفحات"),
            "people": .text("الناس"),
            "expenses": .text("المصاريف"),
            "log": .text("اللي صار"),
            "addTo": .text("ضيف على %@"),
            "more": .text("كمان %@"),
            "nothingOpen": .text("ما في إشي مفتوح."),
            "ofBudget": .text("من %@"),
            "seeExpenses": .text("كل المصاريف"),
            "noPeople": .text("لما تحكيلي عن حدا، بيبيّن هون."),
            "noPages": .text("احكيلي شو بدك تتابع وبعملك جدول أو صفحة."),
            "noPhotos": .text("لسا ما في صور."),
            "search": .text("دوّر بكل إشي: قوائم، ناس، جداول…"),
        ],
        en: [
            "title": .text("My Life"),
            "budget.limit": .text("Monthly budget"),
            "budget.none": .text("No limit"),
            "budget.used": .text("Spent %@ of %@"),
            "budget.where": .text("Where it went"),
            "budget.empty": .text("Nothing spent this month yet."),
            "budget.title": .text("Monthly budget"),
            "budget.near": .text("You've spent %@ of %@ this month, close to the limit."),
            "budget.over": .text("You've spent %@ and your budget is %@: over the limit this month."),
            "stat.spent": .text("Spent this month"),
            "lists": .text("Lists and projects"),
            "tablesPages": .text("Tables and pages"),
            "people": .text("People"),
            "expenses": .text("Expenses"),
            "log": .text("What happened"),
            "addTo": .text("Add to %@"),
            "more": .text("%@ more"),
            "nothingOpen": .text("Nothing open."),
            "ofBudget": .text("of %@"),
            "seeExpenses": .text("All expenses"),
            "noPeople": .text("When you tell me about someone, they show up here."),
            "noPages": .text("Tell me what you want to keep track of and I'll make a table or a page."),
            "noPhotos": .text("No photos yet."),
            "search": .text("Search everything: lists, people, tables…"),
        ]
    )
}
