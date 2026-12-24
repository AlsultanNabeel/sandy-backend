import XCTest
@testable import SandyApp

/// The app says which version it is on every request, and a server that no longer serves it
/// sends it to the update screen instead of a failure on each screen.
@MainActor
final class AppWireTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    func testEveryRequestSaysWhichAppItIs() async throws {
        StubNetwork.install(status: 200, json: #"{"hidden":[],"on":[]}"#)
        _ = try await TestClient.make().getFeatures()
        let sent = try XCTUnwrap(StubNetwork.requests.last)
        XCTAssertEqual(sent.value(forHTTPHeaderField: APIClient.wireHeader), "2")
        XCTAssertEqual(AppInfo.wire, 2)
    }

    func testTooOldAnAppLeadsToTheUpdateScreen() async {
        StubNetwork.install(status: 426, json: #"{"error":"update_app","message":"حدّث التطبيق."}"#)
        let api = TestClient.make()
        var asked = 0
        api.onUpdateRequired = { asked += 1 }
        do {
            _ = try await api.getFeatures()
            XCTFail("a 426 went through")
        } catch let error as APIError {
            XCTAssertEqual(error.kind, .updateRequired)
            XCTAssertEqual(error.message, "حدّث التطبيق.")
            XCTAssertEqual(error.status, 426)
        } catch {
            XCTFail("not an APIError: \(error)")
        }
        XCTAssertEqual(asked, 1)
    }

    /// An account that has not agreed to the AI services: the consent screen, and an error that
    /// reads as a sentence and is not a refusal for good (Siri says it, the outbox waits).
    func testNoConsentYetLeadsToTheConsentScreen() async {
        StubNetwork.install(status: 403, json: #"{"error":"consent_needed","message":"وافق أول."}"#)
        let api = TestClient.make()
        api.token = "t"
        var asked = 0
        api.onConsentNeeded = { asked += 1 }
        do {
            _ = try await api.getFeatures()
            XCTFail("a 403 went through")
        } catch let error as APIError {
            XCTAssertEqual(error.kind, .consentNeeded)
            XCTAssertEqual(error.message, "وافق أول.")
        } catch {
            XCTFail("not an APIError: \(error)")
        }
        XCTAssertEqual(asked, 1)
    }

    func testWithNoSentenceTheAppSaysItsOwn() async {
        StubNetwork.install(status: 426, json: #"{"error":"update_app"}"#)
        do {
            _ = try await TestClient.make().getFeatures()
        } catch let error as APIError {
            XCTAssertEqual(error.message, L10nUpdate.s("line"))
            XCTAssertNotEqual(error.message, "update.line")
        } catch {
            XCTFail("not an APIError: \(error)")
        }
    }
}
