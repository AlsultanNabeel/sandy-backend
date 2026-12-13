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
            "sub.timer":  .text("المؤقّت"),
            "sub.stats":  .text("إحصائيات"),

            // المؤقّت
            "timer.start":       .text("ابدأ"),
            "timer.finish":      .text("خلّصت"),
            "timer.cancel":      .text("إلغاء"),
            "timer.focusMin":    .text("تركيز (دق)"),
            "timer.breakMin":    .text("راحة (دق)"),
            "timer.cycles":      .text("دورات"),
            "timer.scene":       .text("مشهد البداية"),
            "timer.endScene":    .text("مشهد النهاية"),
            "timer.noScene":     .text("بدون مشهد"),
            "timer.label":       .text("على شو بتركّز؟"),
            "timer.labelPlaceholder": .text("مثلاً: مذاكرة فيزياء"),
            "timer.phaseFocus":  .text("تركيز"),
            "timer.phaseBreak":  .text("راحة"),
            "notif.title":       .text("التركيز"),
            "notif.break":       .text("وقت الراحة"),
            "notif.focus":       .text("خلصت الراحة، رجعنا للتركيز"),
            "notif.done":        .text("خلصت جلسة التركيز، عاش"),
            "timer.cycle":       .text("دورة"),
            "timer.alreadyActive": .text("في جلسة شغّالة هلأ."),
            "timer.startError":  .text("ما قدرت أبلّش الجلسة. جرّب كمان مرة."),
            "timer.stopError":   .text("ما قدرت أوقف الجلسة."),

            // إحصائيات
            "stats.historyTitle": .text("آخر الجلسات"),
            "stats.noHistory":    .text("ما في جلسات بعد."),
            "stats.min":          .text("دقيقة"),
            "stats.cancelled":    .text("ملغاة"),
            "stats.week":         .text("هالأسبوع"),
            "stats.weekMinutes":  .text("دقيقة تركيز"),
            "stats.weekDone":     .text("جلسة مكتملة"),
            "stats.weekChart":    .text("دقائق التركيز في كل يوم"),

            "loadError": .text("ما قدرت أجيب جلسات التركيز. اسحب لتحت وجرّب كمان مرة."),
        ],
        en: [
            "sub.timer":  .text("Timer"),
            "sub.stats":  .text("Stats"),

            "timer.start":       .text("Start"),
            "timer.finish":      .text("Done"),
            "timer.cancel":      .text("Cancel"),
            "timer.focusMin":    .text("Focus (min)"),
            "timer.breakMin":    .text("Break (min)"),
            "timer.cycles":      .text("Cycles"),
            "timer.scene":       .text("Start scene"),
            "timer.endScene":    .text("End scene"),
            "timer.noScene":     .text("No scene"),
            "timer.label":       .text("What are you focusing on?"),
            "timer.labelPlaceholder": .text("e.g. Physics study"),
            "timer.phaseFocus":  .text("Focus"),
            "timer.phaseBreak":  .text("Break"),
            "notif.title":       .text("Focus"),
            "notif.break":       .text("Time for a break"),
            "notif.focus":       .text("Break's over, back to focus"),
            "notif.done":        .text("Focus session done, well done"),
            "timer.cycle":       .text("Cycle"),
            "timer.alreadyActive": .text("A session is already running."),
            "timer.startError":  .text("Couldn't start the session. Try again."),
            "timer.stopError":   .text("Couldn't stop the session."),

            "stats.historyTitle": .text("Recent sessions"),
            "stats.noHistory":    .text("No sessions yet."),
            "stats.min":          .text("min"),
            "stats.cancelled":    .text("cancelled"),
            "stats.week":         .text("This week"),
            "stats.weekMinutes":  .text("focus minutes"),
            "stats.weekDone":     .text("sessions done"),
            "stats.weekChart":    .text("Focus minutes each day"),

            "loadError": .text("Couldn't load your focus sessions. Pull to refresh."),
        ]
    )
}
