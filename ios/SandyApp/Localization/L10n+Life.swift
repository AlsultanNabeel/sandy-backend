import Foundation

// Namespace: life: the My Life tab (its cards and the log). The rest comes from blocks.
enum L10nLife {
    static let ns = "life"

    static let table = L10nTable(
        ar: [
            "title": .text("حياتي"),
            "budget.limit": .text("ميزانية الشهر"),
            "budget.none": .text("بدون حد"),
            "budget.where": .text("وين راحت المصاري"),
            "budget.empty": .text("لسا ما صرفت إشي هالشهر."),
            "budget.title": .text("ميزانية الشهر"),
            "budget.near": .text("صرفت %@ من %@ هالشهر، قرّبت توصل الحد."),
            "budget.over": .text("صرفت %@ وميزانيتك %@، تعدّيت الحد هالشهر."),
            "stat.spent": .text("صرفت هالشهر"),
            "lists": .text("القوائم والمشاريع"),
            "tablesPages": .text("الجداول والصفحات"),
            "people": .text("الناس"),
            "log": .text("اللي صار"),
            "ofBudget": .text("من %@"),
            "seeExpenses": .text("كل المصاريف"),
            "all": .text("كل حياتي"),
            "nearLimit": .text("قرّبت توصل الحد"),
            "overLimit": .text("تعدّيت الحد هالشهر"),
            "search": .text("دوّر بكل إشي: قوائم، ناس، جداول…"),
        ],
        en: [
            "title": .text("My Life"),
            "budget.limit": .text("Monthly budget"),
            "budget.none": .text("No limit"),
            "budget.where": .text("Where it went"),
            "budget.empty": .text("Nothing spent this month yet."),
            "budget.title": .text("Monthly budget"),
            "budget.near": .text("You've spent %@ of %@ this month, close to the limit."),
            "budget.over": .text("You've spent %@ and your budget is %@: over the limit this month."),
            "stat.spent": .text("Spent this month"),
            "lists": .text("Lists and projects"),
            "tablesPages": .text("Tables and pages"),
            "people": .text("People"),
            "log": .text("What happened"),
            "ofBudget": .text("of %@"),
            "seeExpenses": .text("All expenses"),
            "all": .text("All my life"),
            "nearLimit": .text("Close to your limit"),
            "overLimit": .text("Over your limit this month"),
            "search": .text("Search everything: lists, people, tables…"),
        ]
    )
}
