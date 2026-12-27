import XCTest
@testable import SandyApp

/// The first run closed in the middle opens where it was, for that account only.
final class OnboardingDraftTests: XCTestCase {
    func testWhatHeTypedIsKeptUntilSaved() async {
        let user = "draft-\(UUID().uuidString)"
        let draft = OnboardingDraft(page: 2, name: "سامر", interests: ["قراءة"])
        draft.save(userId: user)
        await DiskCache.written()
        XCTAssertEqual(OnboardingDraft.load(userId: user), draft)
        XCTAssertNil(OnboardingDraft.load(userId: user + "x"))
        OnboardingDraft.forget(userId: user)
        await DiskCache.written()
        XCTAssertNil(OnboardingDraft.load(userId: user))
    }
}
