import XCTest
@testable import SandyApp

/// The same request is the same one on the server, whatever door it came from, and what the
/// server refuses is said in words (December audit I1-05, I1-07, I1-08, I1-10, I1-15, I3-09, X2-03).
@MainActor
final class SameRequestTests: XCTestCase {
    override func tearDown() {
        StubNetwork.uninstall()
        AskedBySiri.answered()
    }

    func testAnIdIsKeptUntilAClearAnswer() {
        var ids = RequestIDs()
        let first = ids.id(for: "حليب")
        ids.failed("حليب", APIError(message: "", kind: .connection))
        ids.failed("حليب", APIError(message: "", kind: .server, status: 503))
        XCTAssertEqual(ids.id(for: "حليب"), first)
        XCTAssertNotEqual(ids.id(for: "خبز"), first)
        ids.failed("حليب", APIError(message: "", kind: .server, status: 409))
        XCTAssertNotEqual(ids.id(for: "حليب"), first, "refused: the next one is new")
        let second = ids.id(for: "حليب")
        ids.answered("حليب")
        XCTAssertNotEqual(ids.id(for: "حليب"), second, "two real presses are two")
    }

    func testAskedAgainOfSiriIsTheSameMessageForAWhile() {
        let now = Date()
        let first = AskedBySiri.id(for: "ضيفي حليب", now: now)
        XCTAssertEqual(AskedBySiri.id(for: "ضيفي حليب", now: now.addingTimeInterval(60)), first)
        XCTAssertNotEqual(AskedBySiri.id(for: "ضيفي حليب", now: now.addingTimeInterval(3600)), first)
        let kept = AskedBySiri.id(for: "ضيفي حليب", now: now.addingTimeInterval(3600))
        AskedBySiri.answered()
        XCTAssertNotEqual(AskedBySiri.id(for: "ضيفي حليب", now: now.addingTimeInterval(3601)), kept)
    }

    func testATurnThatOutlastsSiriIsStillWorking() {
        XCTAssertTrue(AskedBySiri.stillWorking(APIError(message: "", code: "still_processing", kind: .server,
                                                        status: 504)))
        XCTAssertTrue(AskedBySiri.stillWorking(APIError(message: "", code: "timed_out", kind: .connection)))
        XCTAssertFalse(AskedBySiri.stillWorking(APIError(message: "", kind: .connection)))
    }

    private func refusal(_ status: Int, _ body: String, _ call: (APIClient) async throws -> Void) async -> APIError? {
        StubNetwork.install(status: status, json: body)
        do { try await call(TestClient.make()) } catch { return error as? APIError }
        return nil
    }

    func testAnErrorWithNoSentenceShowsNoCode() async {
        let down = await refusal(503, "<html>Application error</html>") { _ = try await $0.listConversations() }
        XCTAssertEqual(down?.message, L10nErrors.s("restarting"))
        let odd = await refusal(500, #"{"error":"db_unavailable"}"#) { _ = try await $0.listConversations() }
        XCTAssertEqual(odd?.message, L10nErrors.s("failed"))
        XCTAssertEqual(odd?.code, "db_unavailable")
    }

    func testAnUploadOnADeadSessionLeadsToSignIn() async {
        var signedOut = 0
        let error = await refusal(401, "{}") { api in
            api.token = "t"
            api.onUnauthorized = { signedOut += 1 }
            _ = try await api.uploadAttachment(Data([1]), id: "pick-0001", name: "a.png", mime: "image/png") { _ in }
        }
        XCTAssertEqual(error?.kind, .unauthorized)
        XCTAssertEqual(signedOut, 1)
    }

    func testTheAskBarSaysTheServersReason() {
        let limit = APIError(message: "خلصت رسائل اليوم.", code: "quota", kind: .server, status: 429)
        XCTAssertEqual(AskBar.failure(limit), "خلصت رسائل اليوم.")
        XCTAssertEqual(AskBar.failure(APIError(message: "x", kind: .connection)),
                       LanguageManager.shared.s("today.askFailed"))
    }
}
