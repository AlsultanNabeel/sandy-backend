import Foundation

// Namespace: nudge — Sandy's line of the day on Today and its answer field (NudgeAnswerField). Phase 7.
// A question every other day (build the profile gradually) or an LLM-written
// agenda line in Sandy's voice on the days between. FILLED.
enum L10nNudge {
    static let ns = "nudge"

    static let table = L10nTable(
        ar: [
            "answer.placeholder": .text("جوابك…"),
            "answer.send":        .text("أرسل"),
            "answer.failed":      .text("ما وصل جوابك، جرّب كمان مرة."),
        ],
        en: [
            "answer.placeholder": .text("Your answer…"),
            "answer.send":        .text("Send"),
            "answer.failed":      .text("Your answer didn't go through, try again."),
        ]
    )
}
