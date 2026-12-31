import SwiftUI
import XCTest
@testable import SandyApp

/// The way in (signing in, the first run, consent), the bar at the bottom, and the pages behind his
/// name with what a new account has in them.
extension ScreenSnapshots {
    func testTheWayIn() async throws {
        let user = "e30.eyJzdWIiOiJzbmFwcyIsInVzZXJfaWQiOiJzbmFwcyJ9.x"
        let before = Keychain.loadToken()
        defer { Keychain.saveToken(before) }
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(json: "{}")
            try await snap("launch", lang, LaunchView())
            try await snap("auth", lang, AuthView())
            try await snap("consent", lang, ConsentView())
            for page in 0..<(lang == .ar ? 6 : 5) {
                OnboardingDraft(page: page, name: lang == .ar ? "نبيل" : "Nabeel").save(userId: "snaps")
                await DiskCache.written()
                try await snap("first-run-\(page)", lang, state: { $0.api.token = user }, OnboardingView())
            }
            OnboardingDraft.forget(userId: "snaps")
        }
    }

    func testPages() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.pageAnswers)
            let all = ServerFeatures(on: ["hub", "people", "tables", "boards", "tasks"])
            try await snap("tabs", lang, wait: 5, state: { $0.serverFeatures = all }, MainTabView())
            try await snap("persona", lang, height: 1100, NavigationStack { PersonaView() })
            try await snap("weather", lang, NavigationStack { WeatherView() })
            try await snap("scheduled", lang, NavigationStack { ScheduledTasksView() })
            try await snap("skills", lang, NavigationStack { SkillsView() })
            try await snap("people", lang, NavigationStack { PeopleView() })
            try await snap("rules", lang, NavigationStack { RulesView() })
            try await snap("browser", lang, NavigationStack { BrowserView() })
            try await snap("idle", lang, NavigationStack { IdleView() })
            try await snap("photos", lang, NavigationStack { PhotosView() })
            try await snap("account", lang, height: 1100, NavigationStack { AccountView() })
            try await snap("display", lang, NavigationStack { DisplayPage() })
        }
    }

    private static func pageAnswers(_ request: URLRequest) -> (status: Int, body: Data) {
        let json: String
        switch request.url?.path {
        case "/api/scheduled-tasks":
            json = #"{"tasks": [{"id": "t1", "title": "سعر الدهب", "instructions": "x", "every_minutes": 60, "# +
                #""status": "running", "next_at": "2026-12-31T10:00:00+00:00", "failures": 0, "last_error": "", "# +
                #""last_result": "", "unseen": 2, "hours": []}]}"#
        case "/api/skills":
            json = #"{"skills": [{"id": "k1", "name": "فاتورة النت", "description": "كيف بتدفعها", "# +
                #""status": "active", "version": 2, "successes": 3, "last_used_at": "", "tools": [], "# +
                #""blocked": 0}], "auto": true}"#
        case "/api/people": json = #"{"max": 300, "people": [{"id": "p1", "name": "سارة"}]}"#
        case "/api/weather":
            json = #"{"city": "غزة", "description": "Sunny", "temp_c": "20", "sunset": "04:39 PM", "# +
                #""ahead": [{"description": "Light rain", "max_temp_c": "18", "min_temp_c": "11", "rain": 70}]}"#
        default: json = "{}"
        }
        return (200, Data(json.utf8))
    }
}
