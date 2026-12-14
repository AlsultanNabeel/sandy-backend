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
    func snap<V: View>(_ name: String, _ lang: AppLang, wait: Double = 3, _ view: V) async throws {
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

    /// Her parts as the server's catalogue makes them (`node_provision.PART_CATALOGUE`).
    static func robotAnswers(_ request: URLRequest) -> (status: Int, body: Data) {
        switch request.url?.path ?? "" {
        case "/api/devices":
            return (200, Data(#"""
            {"items": [
              {"name": "sandy_head", "online": true, "transport": {"kind": "node", "node_id": "n1", "output": "head"},
               "label": "رقبة ساندي", "control_type": "dimmer", "state": "90",
               "meta": {"min": 0, "max": 180, "levels_only": true, "unit": "deg"}},
              {"name": "sandy_screen", "online": true, "transport": {"kind": "node", "node_id": "n1", "output": "screen"},
               "label": "شاشة ساندي", "control_type": "text", "state": "",
               "meta": {"placeholder": "اكتب اللي بدك يظهر ع وشها", "max_bytes": 255}},
              {"name": "sandy_volume", "online": true, "transport": {"kind": "node", "node_id": "n1", "output": "volume"},
               "label": "صوت ساندي", "control_type": "dimmer", "state": "19",
               "meta": {"min": 0, "max": 100, "levels_only": true, "unit": "percent"}}]}
            """#.utf8))
        case "/api/nodes": return (200, Data(#"{"items": []}"#.utf8))
        default: return (200, Data("{}".utf8))
        }
    }

    func testRobotParts() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.robotAnswers)
            let devices = DevicesStore()
            try await snap("robot-parts", lang, ScrollView {
                RobotPartsSection(store: devices).padding()
                    .task { await devices.load(api: TestClient.make()) }
            })
        }
    }

    /// Home control with scenes on the server but the switch off: no scene card shows.
    func testHomeControlWithoutScenes() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install { request in
                switch request.url?.path ?? "" {
                case "/api/life/scenes":
                    return (200, Data(#"{"items": [{"name": "study", "label": "دراسة", "icon": "📚", "actions": [{"device": "light", "value": "85"}]}]}"#.utf8))
                case "/api/devices":
                    return (200, Data(#"{"items": [{"name": "tv", "label": "التلفزيون", "room": "الصالة", "control_type": "switch", "state": "off", "online": true, "transport": {"kind": "node", "node_id": "n1", "output": "ir"}}]}"#.utf8))
                case "/api/nodes": return (200, Data(#"{"items": []}"#.utf8))
                default: return (200, Data("{}".utf8))
                }
            }
            try await snap("home", lang, NavigationStack { ControlView() })
        }
    }

    /// The one detail card, as the bubble it opens in, for a reminder, a task and an expense.
    func testDetailBubbles() async throws {
        let iso = ISO8601DateFormatter()
        let soon = iso.string(from: Date().addingTimeInterval(2 * 3600 + 600))
        let made = iso.string(from: Date().addingTimeInterval(-3 * 3600))
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.lifeAnswers)
            let ar = lang == .ar
            let reminder = ScheduleItem(id: "r1", kind: "reminder", text: ar ? "خد الدوا" : "Take the pills",
                                        fireAt: soon, recurrence: "FREQ=DAILY", status: "pending",
                                        payload: ["important": .bool(true)], createdAt: made, source: "voice")
            try await snap("detail-reminder", lang, BubbleHost(close: {}) { close in
                BlockDetailCard(subject: .reminder(reminder, allowRepeat: true),
                                title: ar ? "التذكيرات" : "Reminders", save: { _ in }, delete: {}, dismiss: close)
            })
            let task = ListItem(id: "t1", list: "tasks", text: ar ? "اتصل بالبنك" : "Call the bank", done: false,
                                due: soon, priority: "high", data: ["repeat": .string("weekly")],
                                createdAt: made, source: "chat")
            try await snap("detail-task", lang, BubbleHost(close: {}) { close in
                BlockDetailCard(subject: .item(task, isHabit: false, hasNotes: true),
                                title: ar ? "اليوم" : "Today", save: { _ in }, delete: {}, dismiss: close)
            })
            let spent = LogEntry(id: "e1", kind: "expense", text: ar ? "غدا" : "Lunch", at: made,
                                 data: ["amount": .number(35), "category": .string("food")], source: "app")
            try await snap("detail-expense", lang, BubbleHost(close: {}) { close in
                BlockDetailCard(subject: .entry(spent), title: ar ? "مصروف" : "Expense",
                                save: { _ in }, delete: {}, dismiss: close)
            })
            try await snap("add-task", lang, BlockAddSheet {
                BlockDetailCard(subject: .item(ListItem.blank(list: "tasks"), isHabit: false, hasNotes: true),
                                title: ar ? "المهام" : "Tasks", isNew: true,
                                draft: BlockDraft(text: ar ? "اشتري هدية" : "Buy a present"),
                                save: { _ in }, dismiss: {})
            })
        }
    }
}
