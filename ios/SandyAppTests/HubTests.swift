import XCTest
@testable import SandyApp

/// Phase nine's app side: the hub read with its count, a question answered once (gone when it was
/// already answered), a delete asked first; the people he talks about; background work's line; and
/// her live lines, each on screen long enough to read.
@MainActor
final class HubTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    private func paths() -> [String] {
        StubNetwork.requests.map { "\($0.httpMethod ?? "") \($0.url?.path ?? "")" }
    }

    private let page = """
    {"results": [{"kind": "job", "id": "j1", "title": "خلصت: المقارنة", "line": "أرخص بموقع أ",
                  "at": "2026-12-09T08:00:00.123456+00:00", "actions": ["open", "seen"], "thread": "c1"}],
     "drafts": [{"kind": "skill", "id": "s1", "title": "مسودة مهارة", "line": "", "at": "",
                 "actions": ["activate", "delete"]}],
     "waiting": [{"kind": "question", "id": "c1", "title": "بستنّى جوابك", "line": "أحذف ٣ عناصر؟",
                  "at": "2026-12-09T08:00:00+00:00", "actions": ["yes", "no"], "thread": "c1",
                  "nonce": "n1", "expires_at": "2026-12-09T08:10:00+00:00", "destructive": true}],
     "count": 3}
    """

    func testWaitingShowsOnlyWithTheSwitch() {
        XCTAssertTrue(HubAccess.shows(on: ["hub"]))
        XCTAssertFalse(HubAccess.shows(on: ["jobs"]))
        XCTAssertTrue(PeopleAccess.shows(on: ["people"]))
        XCTAssertFalse(PeopleAccess.shows(on: ["hub"]))
    }

    func testTheHubIsReadWithItsCount() async {
        StubNetwork.install(json: page)
        let store = HubStore()
        await store.load(api: TestClient.make())
        XCTAssertEqual(store.count, 3)
        XCTAssertEqual(store.page.waiting.first?.nonce, "n1")
        XCTAssertEqual(store.page.waiting.first?.destructive, true)
        XCTAssertNotNil(store.page.results.first?.date)
        XCTAssertEqual(paths(), ["GET /api/hub"])
    }

    func testADeleteAsksFirstAndASafeYesDoesNot() async {
        StubNetwork.install(json: page)
        let store = HubStore()
        await store.load(api: TestClient.make())
        let question = store.page.waiting[0], draft = store.page.drafts[0], job = store.page.results[0]
        XCTAssertTrue(HubStore.asksFirst(question, action: "yes"))
        XCTAssertFalse(HubStore.asksFirst(question, action: "no"))
        XCTAssertTrue(HubStore.asksFirst(draft, action: "delete"))
        XCTAssertFalse(HubStore.asksFirst(draft, action: "activate"))
        XCTAssertFalse(HubStore.asksFirst(job, action: "seen"))
    }

    func testAnAnswerGoesOnceWithItsNonceAndTheItemGoes() async throws {
        StubNetwork.install(json: page)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        StubNetwork.install(json: #"{"reply": "حذفتهم", "pending": false}"#)
        let reply = await store.act(store.page.waiting[0], action: "yes", api: api)
        XCTAssertEqual(reply, "حذفتهم")
        XCTAssertEqual(paths(), ["POST /api/hub/answer"])
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(
            with: StubNetwork.body(of: StubNetwork.requests[0])) as? [String: String])
        XCTAssertEqual(sent, ["thread": "c1", "nonce": "n1", "said": "yes"])
        XCTAssertTrue(store.page.waiting.isEmpty)
        XCTAssertEqual(store.count, 2)
    }

    /// What is new after her robot's update opens on its card, and seeing it tells the server.
    func testTheRobotsNewsOpensAndIsSeen() async throws {
        StubNetwork.install(json: """
        {"results": [{"kind": "robot_news", "id": "0.14.0", "title": "شو الجديد", "line": "بتتحدّث بالليل",
                      "at": "2026-12-25T01:30:00+00:00", "actions": ["open", "seen"]}],
         "drafts": [], "waiting": [], "count": 1}
        """)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        let news = store.page.results[0]
        XCTAssertTrue(HubItemStyle.opens(news))
        StubNetwork.install(json: "{}")
        await store.seen(news, api: api)
        XCTAssertEqual(paths(), ["POST /api/robot/news/seen"])
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(
            with: StubNetwork.body(of: StubNetwork.requests[0])) as? [String: String])
        XCTAssertEqual(sent, ["version": "0.14.0"])
    }

    /// Two results of one repeating task: opening the newer one left nothing of the older.
    func testOpeningOneResultOfATaskLeavesItsOther() async throws {
        StubNetwork.install(json: """
        {"results": [{"kind": "result", "id": "r2", "title": "الدهب", "line": "ارتفع السعر", "task": "t1",
                      "at": "2026-12-26T09:00:00+00:00", "actions": ["open", "seen"]},
                     {"kind": "result", "id": "r1", "title": "الدهب", "line": "نزل السعر", "task": "t1",
                      "at": "2026-12-26T08:00:00+00:00", "actions": ["open", "seen"]}],
         "drafts": [], "waiting": [], "count": 2}
        """)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        let newer = store.page.results[0]
        StubNetwork.install(json: #"{"ok": true}"#)
        await store.seen(newer, api: api)
        XCTAssertEqual(paths(), ["POST /api/scheduled-tasks/t1/seen"])
        let sent = try XCTUnwrap(JSONSerialization.jsonObject(
            with: StubNetwork.body(of: StubNetwork.requests[0])) as? [String: [String]])
        XCTAssertEqual(sent, ["results": ["r2"]])
        store.drop(newer)
        XCTAssertEqual(store.page.results.map(\.id), ["r1"])
    }

    /// I2-23: a read that left before his «yes» landed after it and showed the question again.
    func testAReadFromBeforeTheAnswerDoesNotBringItBack() async throws {
        StubNetwork.install(json: page)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        let question = store.page.waiting[0]
        StubNetwork.delay("GET", by: 0.4)
        let late = Task { await store.refresh(api: api) }
        try await Task.sleep(nanoseconds: 100_000_000)
        store.drop(question)
        await late.value
        XCTAssertTrue(store.page.waiting.isEmpty)
    }

    func testAQuestionAlreadyAnsweredSaysSoAndGoes() async {
        StubNetwork.install(json: page)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        StubNetwork.install(status: 409, json: #"{"error": "question_gone", "message": "انجاوب قبل"}"#)
        let reply = await store.act(store.page.waiting[0], action: "yes", api: api)
        XCTAssertNil(reply)
        XCTAssertEqual(store.notice, "انجاوب قبل")
        XCTAssertTrue(store.page.waiting.isEmpty)
    }

    func testEachActionGoesItsOwnRoute() async {
        StubNetwork.install(json: page)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        StubNetwork.install(json: "{}")
        await store.act(store.page.results[0], action: "seen", api: api)
        await store.act(store.page.drafts[0], action: "activate", api: api)
        XCTAssertEqual(paths(), ["POST /api/jobs/j1/seen", "POST /api/skills/s1/activate"])
        XCTAssertEqual(store.count, 1)
    }

    /// A service she offered on a call opens its screen; his no goes to the server and it leaves.
    func testAnOfferedServiceOpensItsScreenOrIsRefused() async {
        StubNetwork.install(json: """
        {"results": [], "drafts": [], "count": 1, "waiting": [
          {"kind": "connect", "id": "notion", "title": "نوشن", "line": "أدوّر بصفحاتك",
           "at": "2026-12-09T08:00:00+00:00", "actions": ["open", "refuse"]}]}
        """)
        let api = TestClient.make()
        let store = HubStore()
        await store.load(api: api)
        XCTAssertTrue(HubItemStyle.opens(store.page.waiting[0]))
        StubNetwork.install(json: #"{"ok": true}"#)
        await store.act(store.page.waiting[0], action: "refuse", api: api)
        XCTAssertEqual(paths(), ["POST /api/connections/dismiss"])
        XCTAssertTrue(store.isEmpty)
    }

    func testAHeldQuestionShowsTheTimeItHasLeft() async throws {
        StubNetwork.install(json: page)
        let store = HubStore()
        await store.load(api: TestClient.make())
        let question = store.page.waiting[0]
        let end = try XCTUnwrap(question.expires)
        let lang = LanguageManager.shared
        let left = try XCTUnwrap(HubStore.timeLeft(question, now: end.addingTimeInterval(-7 * 60 + 5), lang: lang))
        XCTAssertTrue(left.contains(7.formatted(.number.locale(AppLocale.current))))
        XCTAssertNil(HubStore.timeLeft(question, now: end, lang: lang))
        XCTAssertNil(HubStore.timeLeft(store.page.results[0], lang: LanguageManager.shared))
    }

    // MARK: - The people he talks about

    func testPeopleAreReadAddedAndForgotten() async throws {
        StubNetwork.install(json: """
        {"people": [{"id": "p1", "name": "أحمد", "relation": "أخوه", "work": "مدير مشاريع", "notes": [],
                     "mentions": 2, "updated_at": "", "last": {"at": "", "about": "صار مدير", "via": "chat"}}],
         "max": 300}
        """)
        let api = TestClient.make()
        let store = PeopleStore()
        await store.load(api: api)
        XCTAssertEqual(store.people.map(\.name), ["أحمد"])
        XCTAssertEqual(store.people[0].line, "أخوه · مدير مشاريع")
        StubNetwork.install(status: 201, json: #"{"person": {"id": "p2", "name": "سامي"}}"#)
        let kept = await store.save(PersonChange(name: "سامي", relation: "", work: "", notes: []), id: nil, api: api)
        XCTAssertTrue(kept)
        XCTAssertEqual(store.people.first?.id, "p2")
        // Forgotten at once with «تراجع» (no question); the server hears of it when the offer ends.
        StubNetwork.install { _ in (204, Data()) }
        let ahmad = try XCTUnwrap(store.people.first { $0.id == "p1" })
        store.remove(ahmad, api: api)
        XCTAssertEqual(store.people.map(\.id), ["p2"])
        XCTAssertEqual(paths(), [], "the delete went before the undo offer ended")
        UndoCenter.shared.undo()
        XCTAssertEqual(Set(store.people.map(\.id)), ["p1", "p2"], "undo did not bring him back")
        store.remove(ahmad, api: api)
        UndoCenter.shared.commitNow()
        for _ in 0..<40 where paths().isEmpty { try? await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertEqual(store.people.map(\.id), ["p2"])
        XCTAssertEqual(paths(), ["DELETE /api/people/p1"])
    }

    func testARefusedPersonShowsTheServersWords() async {
        StubNetwork.install(status: 400, json: #"{"error": "too_long", "message": "الاسم طويل"}"#)
        let store = PeopleStore()
        let kept = await store.save(PersonChange(name: "x", relation: "", work: "", notes: []), id: "p1",
                                    api: TestClient.make())
        XCTAssertFalse(kept)
        XCTAssertEqual(store.notice, "الاسم طويل")
        XCTAssertEqual(paths(), ["PATCH /api/people/p1"])
    }

    // MARK: - Background work and live lines

    func testAJobIsReadAndItsLineSaysTheStep() async throws {
        StubNetwork.install(json: #"{"job": {"id": "j/1", "title": "المقارنة", "status": "running", "steps": 3, "# +
            #""line": ""}}"#)
        let job = try await TestClient.make().backgroundJob(id: "j/1")
        XCTAssertTrue(job.isRunning)
        XCTAssertFalse(job.settled)
        XCTAssertEqual(StubNetwork.requests.first?.url?.absoluteString.contains("/api/jobs/j%2F1"), true)
        XCTAssertNotEqual(JobCard.text(job, lang: LanguageManager.shared),
                          JobCard.text(nil, lang: LanguageManager.shared))
    }

    func testAJobIsStoppedByItsButton() async throws {
        StubNetwork.install(json: #"{"job": {"id": "j1", "title": "المقارنة", "status": "stopped", "told": true}}"#)
        let job = try await TestClient.make().stopBackgroundJob(id: "j1")
        XCTAssertEqual(paths(), ["POST /api/jobs/j1/stop"])
        XCTAssertTrue(job.settled)
    }

    func testTheStreamCarriesTheLineAndTheJobs() async throws {
        StubNetwork.install { _ in
            (200, Data("""
            data: {"step": "web_search", "line": "عم دوّر على أسعار آيفون…"}

            data: {"step": "list_add"}

            data: {"reply": "بخبّرك", "jobs": ["j1", "j2"], "job": "j2", "done": true}

            """.utf8))
        }
        var steps: [String] = []
        let reply = try await TestClient.make().sendMessageStreaming("قارني", onStep: { step, line in
            steps.append(ChatStep.text(step, line: line))
        }, onChunk: { _ in })
        XCTAssertEqual(steps.first, "عم دوّر على أسعار آيفون…")
        XCTAssertEqual(steps.last, ChatStep.label("list_add"))
        XCTAssertEqual(reply.jobs, ["j1", "j2"], "a card for each, so each can be stopped")
    }

    func testEachLineStaysLongEnoughToRead() async throws {
        let pacer = StepPacer(hold: .milliseconds(200))
        var shown: [String] = []
        pacer.say("one") { shown.append($0) }
        pacer.say("two") { shown.append($0) }
        pacer.say("three") { shown.append($0) }
        XCTAssertEqual(shown, ["one"])
        try await Task.sleep(for: .milliseconds(350))
        XCTAssertEqual(shown, ["one", "three"])
        pacer.say("four") { shown.append($0) }
        pacer.stop()
        try await Task.sleep(for: .milliseconds(300))
        XCTAssertEqual(shown, ["one", "three"])
    }

    /// Today's «بانتظارك»: questions first, then what came in, then drafts; a job's parts come with
    /// it; opening a result tells the server it was seen and keeps it until its card closes.
    func testOpeningAResultIsSeeingIt() async throws {
        let withParts = page.replacingOccurrences(of: #""thread": "c1"}],"#, with:
            #""thread": "c1", "parts": [{"type": "link", "url": "https://a.com/x", "site": "a.com"}, "# +
                #"{"type": "nope"}]}],"#)
        StubNetwork.install(json: withParts)
        let store = HubStore()
        let api = TestClient.make()
        await store.load(api: api)
        XCTAssertEqual(store.all.map(\.kind), ["question", "job", "skill"])
        let job = store.page.results[0]
        XCTAssertEqual(job.parts.count, 1)
        XCTAssertNotEqual(job.key, store.page.waiting[0].key)
        StubURLProtocol.requests = []
        await store.seen(job, api: api)
        XCTAssertEqual(paths(), ["POST /api/jobs/j1/seen"])
        XCTAssertEqual(store.all.count, 3)
        store.drop(job)
        XCTAssertEqual(store.all.count, 2)
        XCTAssertEqual(store.count, 2)
    }

    func testTheAskBarSuggestsByTheHour() {
        XCTAssertEqual(AskBar.suggestionsKey(hour: 8), "today.suggest.morning")
        XCTAssertEqual(AskBar.suggestionsKey(hour: 14), "today.suggest.afternoon")
        XCTAssertEqual(AskBar.suggestionsKey(hour: 20), "today.suggest.evening")
        XCTAssertEqual(AskBar.suggestionsKey(hour: 2), "today.suggest.night")
        for key in ["morning", "afternoon", "evening", "night"] {
            XCTAssertFalse(LanguageManager.shared.list("today.suggest." + key).isEmpty)
        }
    }
}
