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


        ]
    )
}
