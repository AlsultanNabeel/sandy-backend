import Foundation

// Namespace: life: the My Life tab (its cards and the log). The rest comes from blocks.
enum L10nLife {
    static let ns = "life"

    static let table = L10nTable(
        ar: [
            "latest": .text("آخر المصاريف"),
            "listened": .text("جلسات الاستماع"),
            "kept": .text("محفوظاتك"),
            "budget.limit": .text("ميزانية الشهر"),
            "budget.none": .text("بدون حد"),
            "budget.where": .text("وين راحت"),
            "budget.empty": .text("لسا ما صرفت إشي هالشهر."),
            "budget.title": .text("ميزانية الشهر"),
            "budget.near": .text("صرفت %@ من %@ هالشهر، قرّبت توصل الحد."),
            "budget.over": .text("صرفت %@ وميزانيتك %@، تعدّيت الحد هالشهر."),
            "stat.spent": .text("صرفت هالشهر"),
            "lists": .text("قوائمك"),
            "tablesPages": .text("جداول وصفحات"),
            "people": .text("الناس"),
            "log": .text("السجل"),
            "ofBudget": .text("من %@ هالشهر"),
            "seeExpenses": .text("كل المصاريف"),
            "nearLimit": .text("ضايل %@ لآخر الشهر"),
            "overLimit": .text("تعدّيت الحد هالشهر"),
            "search": .text("دوّر بكل أشيائك"),
        ],
        en: [
            "latest": .text("Latest"),
            "listened": .text("What she listened to"),
            "kept": .text("What you keep"),
            "budget.limit": .text("Monthly budget"),
            "budget.none": .text("No limit"),
            "budget.where": .text("Where it went"),
            "budget.empty": .text("Nothing spent this month yet."),
            "budget.title": .text("Monthly budget"),
            "budget.near": .text("You've spent %@ of %@ this month, close to the limit."),
            "budget.over": .text("You've spent %@ and your budget is %@: over the limit this month."),
            "stat.spent": .text("Spent this month"),
            "lists": .text("Your lists"),
            "tablesPages": .text("Tables and pages"),
            "people": .text("People"),
            "log": .text("The log"),
            "ofBudget": .text("of %@ this month"),
            "seeExpenses": .text("All expenses"),
            "nearLimit": .text("%@ left this month"),
            "overLimit": .text("Over your limit this month"),
            "search": .text("Search all you keep"),
        ]
    )
}
