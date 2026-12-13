import SwiftUI
import XCTest
@testable import SandyApp

/// Real screens drawn in a window with the server's answers stubbed, saved as pictures to look at:
/// the simulator has no signed-in account to open them by hand. Runs only when asked, with
/// `TEST_RUNNER_SANDY_SNAPS=<folder> scripts/run_ios_tests.sh -only-testing:SandyAppTests/ScreenSnapshots`.
@MainActor
final class ScreenSnapshots: XCTestCase {
    private var folder: URL!

    override func setUpWithError() throws {
        guard let path = ProcessInfo.processInfo.environment["SANDY_SNAPS"], !path.isEmpty else {
            throw XCTSkip("pictures only when SANDY_SNAPS names a folder")
        }
        folder = URL(fileURLWithPath: path)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    override func tearDown() {
        StubNetwork.uninstall()
        LanguageManager.shared.setLang(.ar)
        super.tearDown()
    }

    static let kinds = #"""
    {"kinds": [
      {"name": "shopping", "block": "list", "labels": {"ar": "التسوق", "en": "Shopping"}, "icon": "cart.fill"},
      {"name": "tasks", "block": "list", "labels": {"ar": "المهام", "en": "Tasks"}, "icon": "checklist"},
      {"name": "habits", "block": "list", "labels": {"ar": "العادات", "en": "Habits"}, "icon": "repeat"},
      {"name": "note", "block": "log", "labels": {"ar": "ملاحظة", "en": "Note"}, "icon": "note.text"},
      {"name": "expense", "block": "log", "labels": {"ar": "مصروف", "en": "Expense"}, "icon": "creditcard"}]}
    """#

    /// What a My Life screen is asked for, by path.
    static func lifeAnswers(_ request: URLRequest) -> (status: Int, body: Data) {
        let path = request.url?.path ?? ""
        let json: String
        switch path {
        case "/api/kinds": json = kinds
        case "/api/stats":
            json = #"{"days": [0,1,0,2,0,0,3,1,0,0,2,0,1,0,0,4,0,1,0,0,2,0,0,1,0,3,0,1,2,1], "spent": 80, "habits": 0, "logged": 14, "budget": 0}"#
        case "/api/items/lists": json = #"{"lists": ["project:المطبخ"]}"#
        case "/api/entries":
            json = #"""
            {"items": [{"id": "e1", "kind": "note", "text": "خلصت الكتاب", "at": "2026-12-13T18:30:00+00:00"},
                       {"id": "e2", "kind": "expense", "text": "غدا", "at": "2026-12-13T12:00:00+00:00",
                        "data": {"amount": 35, "category": "food"}}]}
            """#
        default: json = "{}"
        }
        return (200, Data(json.utf8))
    }

    /// Draws `view` in a phone-sized window after `wait`, and keeps it as `<name>.png`.
    func snap<V: View>(_ name: String, _ lang: AppLang, wait: Double = 1.5, _ view: V) async throws {
        LanguageManager.shared.setLang(lang)
        let state = AppState()
        let root = view
            .background(SandyBackground())
            .environmentObject(state)
            .environmentObject(LanguageManager.shared)
            .environment(\.layoutDirection, lang.layoutDirection)
            .environment(\.locale, AppLocale.locale(for: lang))
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 393, height: 852)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: root)
        window.makeKeyAndVisible()
        try await Task.sleep(for: .seconds(wait))
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        let file = folder.appendingPathComponent("\(name)-\(lang.rawValue).png")
        try XCTUnwrap(image.pngData()).write(to: file)
        window.isHidden = true
    }

    func testMyLife() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.lifeAnswers)
            try await snap("life", lang, NavigationStack { LifeView() })
        }
    }
}
