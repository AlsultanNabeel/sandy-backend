import SwiftUI

/// Sandy's line of the day on Today (phase seven): her word instead of the day's sentence, and
/// a question answered right under it.
///
/// مرّة باليوم ساندي بتقلك إشي مبادر: يوم بيوم سؤال تعارف يبني ملفك بالتدريج
/// (بدل جدار تعارف أول مرّة)، وباقي الأيام جملة عن مهام يومك مكتوبة بشخصيتها
/// (تحذير لطيف لو مضغوط، تطمين لو خفيف). المحتوى من `/api/daily-nudge` المخزّن
/// باليوم، فما يتكرّر. هاد المسار المجاني (بدون مفاتيح آبل) — نفس التنبيه بيوصل
/// كدفع بعيد لما التطبيق مسكّر بعد ما تُضاف مفاتيح آبل بالسيرفر.
@MainActor
final class DailyNudgeStore: ObservableObject {
    @Published var nudge: DailyNudge?
    @Published var answer: String = ""
    @Published var submitting = false
    @Published var answered = false
    /// The last answer did not reach the server; the card says so and keeps it to resend.
    @Published var sendFailed = false

    /// The day the line shown is of; a failed fetch leaves it nil so the next ask tries again.
    private var loadedDay: String?
    /// The clock; tests move it.
    var now: () -> Date = { Date() }
    private var fetching = false

    /// Which account the stored day below belongs to.
    ///
    /// They are written to `UserDefaults`, which is one store for the whole
    /// device and outlives the account. Keyed by day alone, the second person
    /// to sign in on this phone inherited the first one's day: their card was
    /// already dismissed, or already answered, before they had seen it — and
    /// the get-to-know-you question they never saw was the one thing that day's
    /// card existed to ask.
    private var userScope = ""

    /// The day he was done with it here (answered or skipped), kept on the phone by day (not as a flag, or tomorrow's would
    /// never show): kept in memory only, the question came back after a relaunch.
    private static let answerKey = "sandy.nudge.answeredOn"

    /// The stored value carries the account with the day, so a value written by
    /// another account can never match. Keeping it in the value rather than the
    /// key means saving it needs no `APIClient`.
    private var scopedToday: String { userScope + "|" + todayKey }

    private var todayKey: String {
        // مفتاح تخزين مش نص معروض: تقويم ميلادي وأرقام لاتينية ثابتة، حتى ما
        // يتغيّر المفتاح لو المستخدم بدّل لغة الجهاز أو تقويمه بنص اليوم.
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = Calendar(identifier: .gregorian)
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: now())
    }

    /// يجلب تنبيه اليوم مرّة (بصمت — التنبيه ميزة لطيفة مش حرجة). A failed fetch is not
    /// "loaded": the next ask (back on Today, a pull to refresh) tries again.
    func loadIfNeeded(api: APIClient) async {
        // A different account is a reload, whatever this store loaded before.
        let uid = api.currentUserId ?? ""
        if uid != userScope {
            userScope = uid
            loadedDay = nil
            nudge = nil
            answer = ""
        }
        // Kept open since yesterday: today has its own line.
        let day = todayKey
        if let loadedDay, loadedDay != day {
            self.loadedDay = nil
            nudge = nil
            answer = ""
            sendFailed = false
        }
        // A question still open is asked about again: he may have answered or skipped it on
        // another device, or told Sandy to stop them. Never under what he is writing.
        let stillOpen = nudge?.isQuestion == true && !answered && !submitting && answer.isEmpty
        guard loadedDay == nil || stillOpen, !fetching else { return }
        fetching = true
        defer { fetching = false }
        answered = UserDefaults.standard.string(forKey: Self.answerKey) == scopedToday
        guard let fetched = try? await api.getDailyNudge(), uid == userScope else { return }
        nudge = fetched
        loadedDay = day
    }

    /// يرسل جواب سؤال التعارف ويخفي البطاقة (اليوم خلص).
    func submit(api: APIClient) async {
        guard let n = nudge, n.isQuestion,
              !answer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        submitting = true
        sendFailed = false
        defer { submitting = false }
        do {
            try await api.answerDailyNudge(qid: n.qid, answer: answer)
            answered = true
            UserDefaults.standard.set(scopedToday, forKey: Self.answerKey)
        } catch {
            // فشل الإرسال — البطاقة بتضل والجواب بالحقل، وبتقول إنه ما وصل.
            sendFailed = true
            Announce.say(LanguageManager.shared.s("nudge.answer.failed"))
        }
    }

    /// «إكس»: not today, on any of his devices. Gone at once; back when the server did not hear.
    func skip(api: APIClient) async -> Bool {
        guard let n = nudge, n.isQuestion, !answered else { return true }
        answered = true
        UserDefaults.standard.set(scopedToday, forKey: Self.answerKey)
        do {
            try await api.skipDailyNudge(qid: n.qid)
            return true
        } catch {
            answered = false
            UserDefaults.standard.removeObject(forKey: Self.answerKey)
            return false
        }
    }

    /// No more questions of the day, until he turns them back on in Profile › Notifications.
    func stopQuestions(api: APIClient) async {
        var prefs = NotificationPrefs.current
        prefs.question = false
        objectWillChange.send()     // `isVisible` reads the switch
        await NotificationPrefs.change(to: prefs, api: api)
    }

    /// هل نعرض البطاقة أصلاً؟ لا لو ما في محتوى، أو أُجيب/أُغلق اليوم، أو أسئلتها موقوفة.
    var isVisible: Bool {
        guard let n = nudge, n.hasContent, !answered else { return false }
        return !n.isQuestion || NotificationPrefs.current.question
    }

    /// Whether what is shown is a question, with its field and its X.
    var asks: Bool { isVisible && nudge?.isQuestion == true }
}
