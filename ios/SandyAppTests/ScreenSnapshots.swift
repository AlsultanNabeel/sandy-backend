import SwiftUI
import XCTest
@testable import SandyApp

/// Real screens drawn in a window with the server's answers stubbed, saved as pictures to look at:
/// the simulator has no signed-in account to open them by hand. Runs only when asked, with
/// `TEST_RUNNER_SANDY_SNAPS=<folder> scripts/run_ios_tests.sh -only-testing:SandyAppTests/ScreenSnapshots`.
@MainActor
final class ScreenSnapshots: XCTestCase {
    private var folder = URL(fileURLWithPath: NSTemporaryDirectory())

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

    /// What a My Life screen is asked for, by path: two lists with things in them, a month's
    /// spending under a limit, three people, a table and a page, and three days of the log.
    static func lifeAnswers(_ request: URLRequest) -> (status: Int, body: Data) {
        let url = request.url
        let path = url?.path ?? ""
        let params = URLComponents(url: url ?? URL(fileURLWithPath: "/"), resolvingAgainstBaseURL: false)?
            .queryItems ?? []
        let list = params.first { $0.name == "list" }?.value ?? ""
        let done = params.first { $0.name == "done" }?.value == "true"
        let iso = ISO8601DateFormatter()
        func at(_ daysBack: Int, _ hour: Int) -> String {
            let day = Calendar.current.date(byAdding: .day, value: -daysBack,
                                            to: Calendar.current.startOfDay(for: Date())) ?? Date()
            return iso.string(from: day.addingTimeInterval(Double(hour) * 3600))
        }
        let json: String
        switch path {
        case "/api/kinds": json = kinds
        case "/api/stats": json = #"{"spent": 240, "budget": 300, "by_category": {"food": 160, "transport": 80}}"#
        case "/api/items/lists": json = #"{"lists": ["project:المطبخ"]}"#
        case "/api/items": json = lifeItems(list, done: done)
        case "/api/people":
            json = #"{"max": 300, "people": [{"id": "p1", "name": "سارة خليل"}, {"id": "p2", "# +
                #""name": "Omar Haddad"}, {"id": "p3", "name": "أبو أحمد"}]}"#
        case "/api/tables":
            json = #"{"tables": [{"id": "tb1", "name": "مصاريف البيت", "fields": [], "rows": 12, "rev": 1, "# +
                #""version": 1}]}"#
        case "/api/boards":
            json = #"{"boards": [{"id": "b1", "title": "رحلة عمّان", "icon": "airplane", "pieces": 4, "version": 1}]}"#
        case "/api/entries":
            json = """
            {"items": [{"id": "e1", "kind": "note", "text": "خلصت الكتاب", "at": "\(at(0, 18))"},
                       {"id": "e2", "kind": "expense", "text": "غدا", "at": "\(at(0, 13))",
                        "data": {"amount": 35, "category": "food"}},
                       {"id": "e3", "kind": "note", "text": "مشيت ساعة", "at": "\(at(1, 7))"},
                       {"id": "e4", "kind": "expense", "text": "بنزين", "at": "\(at(3, 9))",
                        "data": {"amount": 80, "category": "transport"}}]}
            """
        default: json = "{}"
        }
        return (200, Data(json.utf8))
    }

    /// A list's things for `lifeAnswers`, open or done.
    static func lifeItems(_ list: String, done: Bool) -> String {
        switch (list, done) {
        case ("shopping", false):
            return #"{"items": [{"id": "s1", "list": "shopping", "text": "حليب", "done": false}, {"id": "s2", "# +
                #""list": "shopping", "text": "خبز", "done": false}, {"# +
                #""id": "s3", "list": "shopping", "text": "بندورة", "done": false}, {"id": "s4", "# +
                    #""list": "shopping", "text": "قهوة", "done": false}, {"# +
                #""id": "s5", "list": "shopping", "text": "زيت زيتون", "done": false}]}"#
        case ("shopping", true):
            return #"{"items": [{"id": "d1", "list": "shopping", "text": "رز", "done": true}, {"id": "d2", "# +
                #""list": "shopping", "text": "سكر", "done": true}, {"# +
                #""id": "d3", "list": "shopping", "text": "شاي", "done": true}]}"#
        case ("tasks", false):
            return #"{"items": [{"id": "t1", "list": "tasks", "text": "ادفع فاتورة الكهربا", "done": false}, "# +
                #"{"id": "t2", "list": "tasks", "text": "احجز موعد السيارة", "done": false}]}"#
        default: return #"{"items": []}"#
        }
    }

    /// Draws `view` in a phone-sized window after `wait`, and keeps it as `<name>.png`.
    func snap<V: View>(_ name: String, _ lang: AppLang, wait: Double = 3, height: CGFloat = 852,
                       state configure: (AppState) -> Void = { _ in }, _ view: V) async throws {
        LanguageManager.shared.setLang(lang)
        let state = AppState()
        configure(state)
        let root = view
            .background(SandyBackground())
            .environmentObject(state)
            .environmentObject(LanguageManager.shared)
            .environment(\.layoutDirection, lang.layoutDirection)
            .environment(\.locale, AppLocale.locale(for: lang))
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 393, height: height)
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

    /// The redesigned sheets: a task's edit as a Sandy sheet, the month's spending as a bubble.
    func testSheets() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.lifeAnswers)
            let task = ScheduledTask(id: "t1", title: "Gold",
                                     instructions: lang == .ar ? "شوف سعر الدهب" : "Check the gold price",
                                     everyMinutes: 120, status: "running", nextAt: "", failures: 0, lastError: "",
                                     unseen: 0, delivery: nil)
            try await snap("task-edit", lang, TaskEditSheet(task: task, store: ScheduledTasksStore()))
            await LifeStatsStore.shared.load(api: TestClient.make())
            try await snap("spending", lang, ScrollView {
                SpendingCard(dismiss: {})
                    .padding(Theme.Spacing.lg)
                    .background(RoundedRectangle(cornerRadius: 28).fill(Theme.Colors.card))
                    .padding(Theme.Spacing.md)
            })
        }
    }

    func testMyLife() async throws {
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.lifeAnswers)
            try await snap("life", lang, height: 2000, state: {
                $0.serverFeatures = ServerFeatures(on: ["people", "tables", "boards"])
            }, NavigationStack { LifeView() })
            StubNetwork.install(Self.lifeAnswers)
            let shopping = BlockKind(name: "shopping", block: .list, labels: ["ar": "التسوق", "en": "Shopping"],
                                     icon: "cart.fill", prefix: false)
            try await snap("list", lang, NavigationStack { ItemsView(kind: shopping) })
        }
    }

    /// Her parts as the server's catalogue makes them (`node_provision.PART_CATALOGUE`), on a
    /// board that is on or that went off three hours ago.
    static func robotAnswers(online: Bool) -> (URLRequest) -> (status: Int, body: Data) {
        let seen = snapISO(online ? -5 : -3 * 3600 - 60)
        return { request in
            switch request.url?.path ?? "" {
            case "/api/devices":
                return (200, Data(#"""
                {"items": [
                  {"name": "sandy_face", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "face"},
                   "label": "وش ساندي", "control_type": "enum", "state": "happy", "meta": {"values": ["idle", "happy",
                    "curious", "sleepy", "love"]}},
                  {"name": "sandy_new_look", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "new_look"},
                   "label": "شكل ساندي الجديد", "control_type": "switch", "state": "on", "meta": {}},
                  {"name": "sandy_head", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "head"},
                   "label": "رقبة ساندي", "control_type": "dimmer", "state": "90",
                   "meta": {"min": 0, "max": 180, "levels_only": true, "unit": "deg"}},
                  {"name": "sandy_screen", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "screen"},
                   "label": "شاشة ساندي", "control_type": "text", "state": "",
                   "meta": {"placeholder": "", "max_bytes": 255}},
                  {"name": "sandy_volume", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "volume"},
                   "label": "صوت ساندي", "control_type": "dimmer", "state": "60",
                   "meta": {"min": 0, "max": 100, "levels_only": true, "unit": "percent"}},
                  {"name": "sandy_mic_left", "online": \#(online), "transport": {"kind": "node", "node_id": "n1",
                   "output": "mic_left"},
                   "label": "المايك الشمال", "control_type": "switch", "state": "on", "meta": {}}]}
                """#.utf8))
            case "/api/nodes":
                return (200, Data(#"""
                {"items": [{"node_id": "n1", "label": "Sandy", "online": \#(online), "capabilities": ["audio"],
                            "last_seen": "\#(seen)", "firmware_version": "0.13.6",
                            "telemetry": {"mood": 1, "rssi": -60, "ssid": "Home"}}]}
                """#.utf8))
            default: return (200, Data("{}".utf8))
            }
        }
    }

    func testRobot() async throws {
        for lang in [AppLang.ar, .en] {
            for online in [true, false] {
                StubNetwork.install(Self.robotAnswers(online: online))
                try await snap(online ? "robot" : "robot-off", lang, wait: 4, height: 1300,
                               NavigationStack { RobotView() })
            }
            StubNetwork.install(Self.robotAnswers(online: true))
            let devices = DevicesStore()
            await devices.load(api: TestClient.make())
            if let node = devices.nodes.first {
                try await snap("robot-test", lang, wait: 3, height: 1500,
                               NavigationStack { RobotTestView(store: devices, node: node) })
            }
        }
    }

    /// Home control with scenes on the server but the switch off (no scene card shows): taught
    /// gear as tiles, the robot's parts as rows, the board; and the empty screen.
    func testHomeControl() async throws {
        for lang in [AppLang.ar, .en] {
            let ar = lang == .ar
            for empty in [false, true] {
                StubNetwork.install { request in
                    switch request.url?.path ?? "" {
                    case "/api/life/scenes":
                        return (200, Data((#"{"items": [{"name": "study", "label": "دراسة", "icon": "📚", "# +
                            #""actions": [{"device": "light", "value": "85"}]}]}"#).utf8))
                    case "/api/devices":
                        let gear = empty ? "" : #"""
                        {"name": "ac", "label": "\#(ar ? "المكيف" : "AC")", "room": "", "control_type": "ir",
                         "state": "", "online": true,
                         "transport": {"kind": "node", "node_id": "n1", "output": "ir"},
                          "meta": {"buttons": {"power": "x", "temp_up": "y", "temp_down": "z"}}},
                        {"name": "tv", "label": "\#(ar ? "التلفزيون" : "TV")", "room": "", "control_type": "ir",
                         "state": "", "online": true,
                         "transport": {"kind": "node", "node_id": "n1", "output": "ir"}, "meta": {"buttons": {}}},
                        {"name": "lamp", "label": "\#(ar ? "ضو المكتب" : "Desk lamp")", "room": "",
                         "control_type": "switch", "state": "on", "online": true,
                         "transport": {"kind": "node", "node_id": "n1", "output": "relay"}},
                        """#
                        return (200, Data(#"""
                        {"items": [\#(gear)
                          {"name": "sandy_head", "online": true, "transport": {"kind": "node", "node_id": "n1",
                           "output": "head"},
                           "label": "\#(ar ? "رقبة ساندي" : "Sandy's neck")", "control_type": "dimmer", "state": "90",
                            "meta": {"min": 0, "max": 180, "unit": "deg"}},
                          {"name": "sandy_volume", "online": true, "transport": {"kind": "node", "node_id": "n1",
                           "output": "volume"},
                           "label": "\#(ar ? "صوت ساندي" : "Sandy's voice")", "control_type": "dimmer", "state": "60",
                            "meta": {"min": 0, "max": 100, "unit": "percent"}}]}
                        """#.utf8))
                    case "/api/nodes":
                        return (200, Data((#"{"items": [{"node_id": "n1", "label": "Sandy", "online": true, "# +
                            #""capabilities": ["audio"]}]}"#).utf8))
                    default: return (200, Data("{}".utf8))
                    }
                }
                try await snap(empty ? "home-empty" : "home", lang, NavigationStack { ControlView() })
            }
            try await snap("device-add", lang, DeviceSheet(nodes: [], startType: .ir) { _ in })
        }
    }

    /// Focus before a session (the week line, the ring with his words, the numbers line) and
    /// during one.
    func testFocus() async throws {
        let iso = ISO8601DateFormatter()
        let earlier = iso.string(from: Date().addingTimeInterval(-3600))
        for lang in [AppLang.ar, .en] {
            for running in [false, true] {
                let label = lang == .ar ? "مذاكرة فيزيا" : "Physics revision"
                StubNetwork.install { request in
                    switch request.url?.path ?? "" {
                    case "/api/life/focus":
                        return (200, Data((running
                            ? #"{"active": true, "label": "\#(label)", "phase": "focus", "cycle_idx": 2, "# +
                                #""cycles": 4, "focus_min": 25, "break_min": 5, "remaining_sec": 754, "# +
                                #""total_sec": 1500}"#
                            : #"{"active": false}"#).utf8))
                    case "/api/life/focus/history":
                        return (200, Data((#"{"sessions": [{"label": "x", "minutes": 25, "completed": true, "# +
                            #""started_at": "\#(earlier)"}, {"# +
                            #""label": "y", "minutes": 0, "completed": false, "started_at": "\#(earlier)"}]}"#).utf8))
                    default: return (200, Data("{}".utf8))
                    }
                }
                try await snap(running ? "focus-running" : "focus", lang, NavigationStack { FocusView() })
            }
        }
    }

    /// Profile with counts from stubbed answers (facts, people, rules, tasks, home devices, the
    /// robot), its settings, and the edit sheet.
    func testProfile() async throws {
        for lang in [AppLang.ar, .en] {
            let ar = lang == .ar
            StubNetwork.install { request in
                let json: String
                switch request.url?.path ?? "" {
                case "/api/entries": json = #"{"items": [{"id": "f1", "kind": "fact", "text": "x", "# +
                    #""at": "2026-12-01T10:00:00Z"}, {"# +
                    #""id": "f2", "kind": "fact", "text": "y", "at": "2026-12-02T10:00:00Z"}]}"#
                case "/api/people": json = #"{"max": 300, "people": [{"id": "p1", "name": "سارة"}]}"#
                case "/api/learning/rules", "/api/rules": json = #"{"rules": [], "max": 50}"#
                case "/api/devices": json = #"{"items": [{"name": "tv", "label": "TV", "control_type": "ir", "# +
                    #""state": """# +
                    #", "online": true, "transport": {"kind": "node", "node_id": "n1", "output": "ir"}}]}"#
                case "/api/nodes": json = #"{"items": [{"node_id": "n1", "label": "Sandy", "online": true, "# +
                    #""capabilities": ["audio"]}]}"#
                default: json = "{}"
                }
                return (200, Data(json.utf8))
            }
            try await snap("profile", lang, wait: 4, state: { state in
                state.serverFeatures = ServerFeatures(on: ["people"])
                state.onboarding.name = ar ? "نبيل" : "Nabeel"
                state.onboarding.interests = ar ? ["القهوة", "الروبوتات", "الجري"] : ["Coffee", "Robots", "Running"]
            }, ProfileView())
            try await snap("settings", lang, height: 1700, NavigationStack { ProfileSettingsView() })
        }
    }
}

/// A moment `seconds` from now, as the server writes it.
func snapISO(_ seconds: TimeInterval) -> String {
    ISO8601DateFormatter().string(from: Date().addingTimeInterval(seconds))
}
