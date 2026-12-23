import Foundation

// Namespace: focus — the Focus tab (pomodoro timer + stats). Mirrors the web
// studio.focus.* keys. The timer can bind a start/end room scene, so it keeps the
// timer.scene/endScene/noScene keys; scene management itself moved to the Robot
// tab (L10n+Robot.swift).
enum L10nFocus {
    static let ns = "focus"

    static let table = L10nTable(
        ar: [
            // أقسام فرعية

            // المؤقّت
            "timer.start":       .text("ابدأ"),
            "week.line":         .text("هالأسبوع ركّزت %@"),
            "week.none":         .text("لسا ما ركّزت هالأسبوع"),
            "history.title":     .text("الجلسات اللي فاتت"),
            "history.today":     .text("اليوم"),
            "history.yesterday": .text("مبارح"),
            "history.noLabel":   .text("بدون عنوان"),
            "history.stopped":   .text("وقّفتها"),
            "history.groupBy":   .text("قسّم حسب"),
            "history.byDay":     .text("يوم"),
            "history.byWeek":    .text("أسبوع"),
            "history.byMonth":   .text("شهر"),
            "history.thisWeek":  .text("هالأسبوع"),
            "history.weekOf":    .text("أسبوع %@"),
            "history.thisMonth": .text("هالشهر"),
            "history.count":     .text("جلسة|جلستين|%@ جلسات|%@ جلسة"),
            "history.search":    .text("دوّر على جلسة"),
            "history.empty":     .text("لسا ما في جلسات خلصت."),
            "history.noMatch":   .text("ما في جلسة فيها هالكلمة."),
            "history.older":     .text("اعرض الأقدم"),
            "history.loadFailed": .text("ما قدرت أجيب الجلسات، اسحب لتحت وجرّب كمان مرة."),
            "history.open":      .text("بتفتح الجلسات"),
            "history.fold":      .text("بتسكّر الجلسات"),
            "history.row":       .text("كل الجلسات، مع بحث وتقسيم"),
            "line.numbers":      .text("تركيز %@ · راحة %@ · دورات %@"),
            "line.cycle":        .text("الدورة %@ من %@"),
            "numbers.title":     .text("الوقت"),
            "numbers.hint":      .text("بتغيّر دقايق التركيز والراحة وعدد الدورات"),
            "numbers.focus":     .text("دقايق التركيز"),
            "numbers.break":     .text("دقايق الراحة"),
            "numbers.cycles":    .text("الدورات"),
            "timer.finish":      .text("خلّصت"),
            "timer.cancel":      .text("إلغاء"),
            "timer.scene":       .text("مشهد البداية"),
            "timer.endScene":    .text("مشهد النهاية"),
            "timer.noScene":     .text("بدون مشهد"),
            "timer.label":       .text("على شو بتركّز؟"),
            "timer.phaseFocus":  .text("تركيز"),
            "timer.phaseBreak":  .text("راحة"),
            "notif.title":       .text("التركيز"),
            "notif.break":       .text("وقت الراحة"),
            "notif.focus":       .text("خلصت الراحة، رجعنا للتركيز"),
            "notif.done":        .text("خلصت جلسة التركيز، عاش"),
            "timer.alreadyActive": .text("في جلسة شغّالة هلأ."),
            "timer.startError":  .text("ما قدرت أبلّش الجلسة. جرّب كمان مرة."),
            "timer.stopError":   .text("ما قدرت أوقف الجلسة."),
            "timer.unknown":     .text("ما وصلت للسيرفر، فمش عارفة إذا في جلسة شغّالة."),

            // إحصائيات

        ],
        en: [

            "timer.start":       .text("Start"),
            "week.line":         .text("This week: %@ of focus"),
            "week.none":         .text("No focus yet this week"),
            "history.title":     .text("Past sessions"),
            "history.today":     .text("Today"),
            "history.yesterday": .text("Yesterday"),
            "history.noLabel":   .text("No label"),
            "history.stopped":   .text("Stopped"),
            "history.groupBy":   .text("Group by"),
            "history.byDay":     .text("Day"),
            "history.byWeek":    .text("Week"),
            "history.byMonth":   .text("Month"),
            "history.thisWeek":  .text("This week"),
            "history.weekOf":    .text("Week of %@"),
            "history.thisMonth": .text("This month"),
            "history.count":     .text("%@ session|%@ sessions"),
            "history.search":    .text("Search sessions"),
            "history.empty":     .text("No finished sessions yet."),
            "history.noMatch":   .text("No session has that word."),
            "history.older":     .text("Show older"),
            "history.loadFailed": .text("I couldn't load the sessions. Pull down to try again."),
            "history.open":      .text("Shows the sessions"),
            "history.fold":      .text("Hides the sessions"),
            "history.row":       .text("Every session, with search and grouping"),
            "line.numbers":      .text("Focus %@ · Break %@ · Rounds %@"),
            "line.cycle":        .text("Round %@ of %@"),
            "numbers.title":     .text("Timing"),
            "numbers.hint":      .text("Changes the focus and break minutes and the rounds"),
            "numbers.focus":     .text("Focus minutes"),
            "numbers.break":     .text("Break minutes"),
            "numbers.cycles":    .text("Rounds"),
            "timer.finish":      .text("Done"),
            "timer.cancel":      .text("Cancel"),
            "timer.scene":       .text("Start scene"),
            "timer.endScene":    .text("End scene"),
            "timer.noScene":     .text("No scene"),
            "timer.label":       .text("What are you focusing on?"),
            "timer.phaseFocus":  .text("Focus"),
            "timer.phaseBreak":  .text("Break"),
            "notif.title":       .text("Focus"),
            "notif.break":       .text("Time for a break"),
            "notif.focus":       .text("Break's over, back to focus"),
            "notif.done":        .text("Focus session done, well done"),
            "timer.alreadyActive": .text("A session is already running."),
            "timer.startError":  .text("Couldn't start the session. Try again."),
            "timer.stopError":   .text("Couldn't stop the session."),
            "timer.unknown":     .text("I can't reach the server, so I don't know if a session is running."),


        ]
    )
}
