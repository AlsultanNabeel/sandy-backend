import XCTest
@testable import SandyApp

/// Audit batch three: the session, sign-out and switching accounts.
@MainActor
final class SessionTests: XCTestCase {
    /// I1-02: one failed read of the switches took his tables and pages off the screen until
    /// the app was closed and opened.
    func testTheSwitchesStayWhenTheirReadFails() async {
        defer { StubNetwork.uninstall() }
        let state = AppState()
        state.api.token = SessionTests.token("features-\(UUID().uuidString.prefix(8))")
        StubNetwork.install(json: #"{"on":["tables","boards"],"hidden":[]}"#)
        await state.refreshFeatures()
        XCTAssertTrue(state.showsTables)
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        await state.refreshFeatures()
        XCTAssertTrue(state.showsTables)
        await DiskCache.written()
        XCTAssertEqual(DiskCache.load(ServerFeatures.self, key: "features", userId: state.api.currentUserId)?.on,
                       ["tables", "boards"])
    }

    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    /// K1: the server renews a day-old token; a week in, the user was signed out instead.
    func testARenewedTokenIsKept() async throws {
        let api = TestClient.make()
        api.token = "old"
        StubNetwork.install(status: 200, json: "[]")
        StubURLProtocol.headers = [APIClient.renewedHeader: "new"]
        _ = try? await api.getFeatures()
        XCTAssertEqual(api.token, "new")
    }

    /// K1: a renewal for a request sent before a sign-out or a switch is not taken.
    func testARenewalForAnotherSessionIsNotTaken() throws {
        let api = TestClient.make()
        api.token = "second"
        let resp = try XCTUnwrap(HTTPURLResponse(url: URL(string: "https://example.test")!, statusCode: 200,
                                                 httpVersion: nil,
                                                 headerFields: [APIClient.renewedHeader: "first-renewed"]))
        api.keepRenewed(resp, sent: "first")
        XCTAssertEqual(api.token, "second")
        api.token = nil
        api.keepRenewed(resp, sent: "first")
        XCTAssertNil(api.token, "a renewal signed a signed-out phone back in")
    }

    /// Signing the other devices out ends every token, this phone's too: it goes on with the new
    /// one, and a call that was under way with the old one does not sign him out here.
    func testSigningTheOthersOutKeepsThisPhoneIn() async throws {
        let api = TestClient.make()
        api.token = "old"
        var endedHere = false
        api.onUnauthorized = { endedHere = true }
        let dead = try XCTUnwrap(HTTPURLResponse(url: URL(string: "https://example.test")!, statusCode: 401,
                                                 httpVersion: nil, headerFields: nil))
        StubNetwork.install(status: 200, json: #"{"ok":true,"token":"new"}"#)
        let answer = StubURLProtocol.handler
        StubURLProtocol.handler = { request in
            _ = try? api.accepted(dead, body: Data(), sent: "old")
            return answer?(request) ?? (500, Data())
        }
        try await api.signOutOthers(pushToken: "mine")
        XCTAssertEqual(api.token, "new")
        XCTAssertFalse(endedHere, "a call under way signed this phone out")
        let body = try XCTUnwrap(StubNetwork.requests.last?.httpBody)
        XCTAssertEqual((try JSONSerialization.jsonObject(with: body) as? [String: String])?["push_token"], "mine")

        // Refused: the session it had goes on, and its real end is seen again.
        StubNetwork.install(status: 503, json: #"{"error":"unavailable"}"#)
        do { try await api.signOutOthers(pushToken: nil); XCTFail("a refusal passed") } catch {}
        XCTAssertEqual(api.token, "new")
        _ = try? api.accepted(dead, body: Data(), sent: "new")
        XCTAssertTrue(endedHere)
    }

    /// A changed password ends every token as well: this phone goes on with the new one, and a wrong
    /// current password (a 403) ends nothing.
    func testChangingThePasswordKeepsThisPhoneIn() async throws {
        let api = TestClient.make()
        api.token = "old"
        var endedHere = false
        api.onUnauthorized = { endedHere = true }
        StubNetwork.install(status: 403, json: #"{"error":"wrong_password","message":"no"}"#)
        do {
            try await api.changePassword(current: "a", new: "b", pushToken: nil)
            XCTFail("a refusal passed")
        } catch { XCTAssertEqual((error as? APIError)?.code, "wrong_password") }
        XCTAssertEqual(api.token, "old")
        StubNetwork.install(status: 200, json: #"{"ok":true,"token":"new"}"#)
        try await api.changePassword(current: "a", new: "b", pushToken: "mine")
        XCTAssertEqual(api.token, "new")
        XCTAssertFalse(endedHere)
    }

    /// Asking for a code signs nobody in; the code with a password does.
    func testTheCodeOpensTheAccountNotTheAsking() async throws {
        let api = TestClient.make()
        StubNetwork.install(status: 200, json: #"{"ok":true}"#)
        try await api.askForCode(email: "a@b.co", why: .forgot)
        XCTAssertNil(api.token)
        StubNetwork.install(status: 200, json: #"{"token":"t","onboarding_done":true,"consent_needed":false}"#)
        let arrival = try await api.confirmEmail("a@b.co", code: "12345678", password: "longenough")
        XCTAssertEqual(api.token, "t")
        XCTAssertTrue(arrival.onboardingDone)
    }

    /// An unsigned token for `uid`: the client reads the account from it, never checks it.
    static func token(_ uid: String) -> String {
        func b64url(_ s: String) -> String {
            Data(s.utf8).base64EncodedString().replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        }
        return "\(b64url("{\"alg\":\"HS256\"}")).\(b64url("{\"user_id\":\"\(uid)\"}")).sig"
    }

    private func sentWrites() -> Int {
        StubNetwork.requests.filter { $0.url?.path == "/api/items" && $0.httpMethod == "POST" }.count
    }

    /// K1: the session ended with a change still unsent: it waits for its own account,
    /// is never sent for another one, and is not wiped by the sign-out.
    func testAnEndedSessionKeepsItsUnsentChangeForItsOwnerOnly() async throws {
        let owner = "owner-\(UUID().uuidString.prefix(8))", other = "other-\(UUID().uuidString.prefix(8))"
        let api = TestClient.make()
        api.token = Self.token(owner)
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        try await Outbox.shared.send(api, "/api/items", method: "POST", body: ["text": "حليب"])
        XCTAssertEqual(Outbox.shared.count, 1)

        // The session ends by itself: the token goes, the caches go, the outbox stays.
        api.token = nil
        DiskCache.clearAll(except: Outbox.fileKey)
        // The wipe walks every account folder on the phone (each run of the tests adds some)
        // and can take over a second: left running, the next tests' writes queued behind it
        // and testTheOutboxIsDroppedNotSentBeforeAReset found no file within its second.
        await DiskCache.written()
        XCTAssertEqual(DiskCache.load([Outbox.QueuedWrite].self, key: Outbox.fileKey, userId: owner)?.count, 1,
                       "signing out wiped the change made offline")

        StubNetwork.install(status: 200, json: "{}")
        await Outbox.shared.drain(api)
        XCTAssertEqual(sentWrites(), 0, "sent with no one signed in")
        api.token = Self.token(other)
        await Outbox.shared.drain(api)
        XCTAssertEqual(sentWrites(), 0, "another account sent it")
        api.token = Self.token(owner)
        await Outbox.shared.drain(api)
        XCTAssertEqual(sentWrites(), 1, "the owner's change never went out")
        XCTAssertTrue(Outbox.shared.isEmpty)
    }

    /// K5: «reset my data» wiped the server only; the outbox then sent the old changes and
    /// brought rows back. It is dropped before the reset, not sent.
    func testTheOutboxIsDroppedNotSentBeforeAReset() async throws {
        let owner = "reset-\(UUID().uuidString.prefix(8))"
        let api = TestClient.make()
        api.token = Self.token(owner)
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        try await Outbox.shared.send(api, "/api/items", method: "POST", body: ["text": "حليب"])
        Outbox.shared.discard()
        await DiskCache.written()
        XCTAssertEqual(DiskCache.load([Outbox.QueuedWrite].self, key: Outbox.fileKey, userId: owner)?.count, 0)
        StubNetwork.install(status: 200, json: "{}")
        await Outbox.shared.drain(api)
        XCTAssertEqual(sentWrites(), 0, "a change from before the reset was sent after it")
    }

    /// A write with no one signed in is refused, not queued: it used to bind the outbox to
    /// no account, and the next drain reloaded and sent what had just been dropped.
    func testAWriteWithNoOneSignedInIsNotQueued() async {
        let api = TestClient.make()
        StubNetwork.install(status: 200, json: "{}")
        do {
            try await Outbox.shared.send(api, "/api/items", method: "POST", body: ["text": "حليب"])
            XCTFail("queued with no one signed in")
        } catch {
            XCTAssertEqual((error as? APIError)?.kind, .unauthorized)
        }
        XCTAssertEqual(sentWrites(), 0)
    }

    /// K3: My Life's numbers live in a shared store; the next account on the phone saw them.
    func testMyLifeNumbersDoNotOutliveTheSession() throws {
        StubNetwork.install(status: 200, json: "{}")
        let now = ISO8601DateFormatter().string(from: Date())
        let entry = try JSONDecoder().decode(LogEntry.self, from: Data("""
            {"id":"e1","kind":"expense","text":"قهوة","at":"\(now)","data":{"amount":7}}
            """.utf8))
        LogStore.noteMade(entry)
        LifeStatsStore.shared.setBudget(api: TestClient.make(), 500)
        LifeStatsStore.shared.setCurrency(api: TestClient.make(), "ILS")
        XCTAssertEqual(LifeStatsStore.shared.stats.currency, "ILS")
        XCTAssertEqual(LifeStatsStore.shared.stats.spent, 7)
        SessionReset.clearShared()
        XCTAssertEqual(LifeStatsStore.shared.stats.spent, 0, "the last account's spending showed")
        XCTAssertEqual(LifeStatsStore.shared.stats.budget ?? 0, 0, "the last account's budget showed")
        XCTAssertNil(LifeStatsStore.shared.stats.currency, "the last account's currency showed")
    }

    /// K4: a list still loading when the account left (signed out, or switched to another)
    /// came back and showed, cached and published the old account's rows.
    func testALateReplyAfterASwitchShowsAndSavesNothing() async throws {
        let first = "first-\(UUID().uuidString.prefix(8))"
        let api = TestClient.make()
        api.token = Self.token(first)
        StubNetwork.install(status: 200, json: """
            {"items":[{"id":"t1","list":"tasks","text":"مهمة الحساب الأول","done":false}]}
            """)
        StubNetwork.delay("GET", by: 0.4)
        let store = ItemsStore(list: "tasks")
        let loading = Task { await store.load(api: api) }
        try await Task.sleep(nanoseconds: 100_000_000)
        AccountSession.next()
        api.token = Self.token("second")
        await loading.value
        XCTAssertTrue(store.items.isEmpty, "the first account's tasks showed for the second")
        store.items = []
        await DiskCache.written()
        XCTAssertNil(DiskCache.load([ListItem].self, key: "items.tasks.open", userId: first),
                     "the store from before the switch still wrote its cache")
    }

    /// S1: after sign-out the morning and evening nudges still had the last account's open
    /// tasks and habit names, and coming back to the front scheduled them again.
    func testNudgesForgetTheAccountAndWaitForTheNextSession() throws {
        let notes = NotificationManager.shared
        notes.sessionBegan()
        notes.setOpenTasks(3)
        notes.setHabits(left: ["ركض"], total: 1)
        XCTAssertEqual(notes.nudgeInputs()?.habitsLeft, ["ركض"])
        notes.clearForSignOut()
        notes.setHabits(left: ["ركض"], total: 1)
        XCTAssertNil(notes.nudgeInputs(), "nudges were built with no one signed in")
        notes.sessionBegan()
        let fresh = try XCTUnwrap(notes.nudgeInputs())
        XCTAssertEqual(fresh.tasks, 0)
        XCTAssertEqual(fresh.habitsLeft, [], "the last account's habit names reached the next one")
    }

    /// M1: a minimised call went on after sign-out, the mic sending as the old account.
    func testSignOutEndsTheCall() {
        let call = GeminiLiveManager.shared
        call.phase = .listening
        SessionReset.clearShared()
        XCTAssertEqual(call.phase, .idle, "the call outlived the session")
        XCTAssertFalse(call.inCall)
    }

    /// A7: the focus Live Activity stayed after sign-out, and its «stop» went out with the
    /// next account's token.
    func testAFocusStopWithNoActivityUpSendsNothing() async throws {
        StubNetwork.install(status: 200, json: "{}")
        SessionReset.clearShared()
        FocusLiveActivity.shared.stopFromLink()
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertFalse(StubNetwork.requests.contains { $0.url?.path == "/api/life/focus/stop" },
                       "a stale focus stop reached the server")
    }

    /// K7: a delete still offered for «تراجع» at sign-out stayed up and was sent with the
    /// next account's token; now it goes first, within a short limit, or is dropped.
    func testAPendingUndoIsSentBeforeSignOutWithinALimitAndNeverAfter() async {
        let undo = UndoCenter.shared
        var sent = 0
        undo.offer("حذفت", icon: "trash", undo: {}, commit: { sent += 1 })
        await undo.commitBeforeSignOut()
        XCTAssertEqual(sent, 1, "the pending delete never went out")

        undo.offer("حذفت", icon: "trash", undo: {}, commit: { try? await Task.sleep(for: .seconds(10)) })
        let began = Date()
        await undo.commitBeforeSignOut(limit: .milliseconds(200))
        XCTAssertLessThan(Date().timeIntervalSince(began), 2, "no network held the sign-out up")

        undo.offer("حذفت", icon: "trash", undo: {}, commit: { sent += 1 })
        SessionReset.clearShared()
        undo.commitNow()
        await Task.yield()
        XCTAssertEqual(sent, 1, "the offer outlived the session and went out as the next account")
    }

    /// K6: «talk to Sandy» tapped while signed out waited with no time, and the call (and
    /// the mic) opened by itself minutes later once sign-in was done.
    func testACallLinkWaitsAMinuteAtMostAndNotAcrossASignOut() {
        let router = DeepLinkRouter.shared
        router.ask(.call)
        XCTAssertNil(router.take(now: Date().addingTimeInterval(DeepLinkRouter.pendingLife + 1)),
                     "a call link opened minutes after it was tapped")
        router.ask(.call)
        SessionReset.clearShared()
        XCTAssertNil(router.take(), "a call link outlived the sign-out")
        router.ask(.chat)
        XCTAssertEqual(router.take(), .chat)
        XCTAssertNil(router.take(), "a link is taken once")
    }

    /// S7: notification settings were pulled only when their screen opened, a change saved
    /// offline was lost and overwritten by the server's copy, and sign-out kept them for the
    /// next account.
    func testNotificationSettingsSurviveOfflineAndFollowTheAccount() async {
        let api = TestClient.make()
        api.token = Self.token("prefs")
        var quiet = NotificationPrefs()
        quiet.quietStart = "22:00"
        quiet.quietEnd = "07:00"
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        await NotificationPrefs.change(to: quiet, api: api)
        XCTAssertTrue(NotificationPrefs.unsent)

        // Back online, the server still has the old copy: ours goes up, theirs does not win.
        StubNetwork.install(status: 200, json: #"{"reminders":true,"daily":true,"proactive":true,"quiet_start":"","# +
            #""quiet_end":""}"#)
        await NotificationPrefs.pull(api: api)
        XCTAssertEqual(NotificationPrefs.current.quietStart, "22:00", "the offline change was overwritten")
        XCTAssertFalse(NotificationPrefs.unsent)
        XCTAssertTrue(StubNetwork.requests.contains { $0.httpMethod == "POST" })

        // A pull with nothing unsent takes the server's copy (another phone, a reinstall).
        await NotificationPrefs.pull(api: api)
        XCTAssertEqual(NotificationPrefs.current.quietStart, "")

        quiet.save()
        SessionReset.clearShared()
        XCTAssertEqual(NotificationPrefs.current, NotificationPrefs(), "the last account's settings stayed")
    }

    /// F15: three sign-in codes had no sentence and reached the user as machine words.
    func testEverySignInCodeHasASentence() {
        for code in ["too_many_attempts", "invalid_token", "auth_not_configured", "invalid_credentials"] {
            let error = APIError(message: code, code: code, kind: .server)
            for ar in [true, false] {
                XCTAssertNotEqual(AuthView.authErrorText(error, ar: ar), code, "\(code) showed as is")
            }
        }
    }

    /// Final audit: closing Google's or Apple's window showed the system's own words as an error.
    func testClosingTheSignInWindowIsNotAnError() {
        for (domain, code) in [("com.google.GIDSignIn", -5),
                               ("com.apple.AuthenticationServices.AuthorizationError", 1001)] {
            XCTAssertEqual(AuthView.authErrorText(NSError(domain: domain, code: code), ar: true), "")
        }
        XCTAssertFalse(AuthView.authErrorText(NSError(domain: "com.google.GIDSignIn", code: -1), ar: true).isEmpty)
    }

    /// After «reset my data» the main screen is built again and the Account screen that
    /// said «done» is gone: the message is posted where the new screen shows it, briefly.
    func testTheResetDoneMessageOutlivesTheRebuiltScreenBriefly() throws {
        let center = NoticeCenter.shared
        center.post("انمسح كل إشي")
        let first = try XCTUnwrap(center.notice)
        center.post("انمسح كل إشي")
        center.expire(first.id)
        XCTAssertNotNil(center.notice, "an older message's timer took down the newer one")
        center.expire(try XCTUnwrap(center.notice).id)
        XCTAssertNil(center.notice)
        center.post("انمسح كل إشي")
        SessionReset.clearShared()
        XCTAssertNil(center.notice, "a message outlived the sign-out")
    }

    /// The city and what Today knew of his home went on to the next account on the phone.
    func testSigningOutForgetsTheCityAndTheHome() {
        let keys = [WeatherStore.cityKey, TodayView.hasHomeKey, TodayView.hasRobotKey]
        for key in keys { UserDefaults.standard.set("x", forKey: key) }
        SessionReset.clearShared()
        for key in keys { XCTAssertNil(UserDefaults.standard.object(forKey: key), key) }
    }

    /// I1-09: a renewed sign-in landing as he signs out signed him in again.
    func testARenewalNeverUndoesASignOut() throws {
        let renewed = SessionTests.token("b")
        let answer = try XCTUnwrap(HTTPURLResponse(url: URL(string: "https://example.com")!, statusCode: 200,
                                                   httpVersion: nil, headerFields: [APIClient.renewedHeader: renewed]))
        for _ in 0..<300 {
            let api = TestClient.make()
            let first = SessionTests.token("a")
            api.token = first
            DispatchQueue.concurrentPerform(iterations: 8) { n in
                if n == 4 { api.token = nil } else { api.keepRenewed(answer, sent: first) }
            }
            XCTAssertNil(api.token)
        }
    }

    /// Final audit: the profile asked for just before a sign-out landed after it, and the next
    /// account was called by the last one's name.
    func testAProfileReadAcrossASignOutIsDropped() async throws {
        let state = AppState()
        state.api.token = Self.token("profile")
        StubNetwork.install(json: #"{"done":true,"preferred_name":"سلمى","interests":[],"name":""}"#)
        StubNetwork.delay("GET", by: 0.4)
        let reading = Task { await state.refreshOnboarding() }
        try await Task.sleep(for: .milliseconds(100))
        state.signOut()
        await reading.value
        XCTAssertEqual(state.onboarding.preferredName, "", "the last account's name stayed for the next one")
    }
}
