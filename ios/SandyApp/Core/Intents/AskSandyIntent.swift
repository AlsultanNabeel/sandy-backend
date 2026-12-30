import AppIntents
import Foundation

// «اسأل ساندي» من سيري بدون فتح التطبيق؛ بيروح لـ POST /api/agent بنفس خيط المستخدم.

private struct AskSandyRequestBody: Encodable {
    let message: String
    let client_msg_id: String
}

/// The last question whose answer did not come in time, and the id it went under: asked again
/// within ten minutes it is the same message, so what it does is not done twice.
enum AskedBySiri {
    private static let key = "siri.unanswered"
    private static let keptFor: TimeInterval = 600

    static func id(for question: String, now: Date = Date()) -> String {
        if let last = UserDefaults.standard.dictionary(forKey: key),
           last["question"] as? String == question, let id = last["id"] as? String,
           let at = last["at"] as? Date, now.timeIntervalSince(at) < keptFor { return id }
        let id = ClientID.make()
        UserDefaults.standard.set(["question": question, "id": id, "at": now], forKey: key)
        return id
    }

    static func answered() { UserDefaults.standard.removeObject(forKey: key) }

    /// Still being answered: it took longer than Siri waits, or its first asking still runs.
    static func stillWorking(_ error: Error) -> Bool {
        guard let error = error as? APIError else { return false }
        return error.code == "timed_out" || error.code == "still_processing" || error.status == 504
    }
}

private struct AskSandyResponse: Decodable {
    let reply: String?
}

struct AskSandyIntent: AppIntent {
    static var title: LocalizedStringResource = "Ask Sandy"
    static var description = IntentDescription("Ask Sandy anything and hear her answer.")
    static var openAppWhenRun: Bool = false

    // اختياري: عبارة سيري ما فيها نص حر، فسيري بتسأل عنه.
    @Parameter(title: "Question") var question: String?

    static var parameterSummary: some ParameterSummary {
        Summary("Ask Sandy \(\.$question)")
    }

    func perform() async throws -> some IntentResult & ReturnsValue<String> & ProvidesDialog {
        let q = (question ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else {
            throw $question.needsValueError(IntentAPI.dialog("شو بدك تسأل ساندي؟",
                                                             "What do you want to ask Sandy?"))
        }
        let api = try IntentAPI.make()
        let res: AskSandyResponse
        do {
            // Siri gives up on an intent at about 30 s: she says so before that.
            res = try await api.fetch("/api/agent", method: "POST",
                                      body: AskSandyRequestBody(message: q, client_msg_id: AskedBySiri.id(for: q)),
                                      timeout: 24)
        } catch where AskedBySiri.stillWorking(error) {
            let text = said(
                IntentAPI.isArabic,
                "لسا عم بشتغل عليها وبخلّصها لحالي. إذا بدك الجواب، اسألني نفس السؤال بعد دقيقة.",
                "I'm still on it and will finish on my own. For the answer, ask me the same thing in a minute.")
            return .result(value: text, dialog: IntentDialog(stringLiteral: text))
        }
        AskedBySiri.answered()
        // سيري بتقرا علامات الماركداون حرفياً.
        let reply = (res.reply ?? "")
            .replacingOccurrences(of: "**", with: "")
            .replacingOccurrences(of: "__", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let text = reply.isEmpty
            ? said(IntentAPI.isArabic, "ما وصلني رد هلّق، جرّب كمان شوي.",
                   "I didn't get an answer just now, try again in a bit.")
            : reply
        return .result(value: text, dialog: IntentDialog(stringLiteral: text))
    }
}
