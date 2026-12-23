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
        case "/api/items":
            switch (list, done) {
            case ("shopping", false):
                json = #"{"items": [{"id": "s1", "list": "shopping", "text": "حليب", "done": false}, {"id": "s2", "# +
                    #""list": "shopping", "text": "خبز", "done": false}, {"# +
                    #""id": "s3", "list": "shopping", "text": "بندورة", "done": false}, {"id": "s4", "# +
                        #""list": "shopping", "text": "قهوة", "done": false}, {"# +
                    #""id": "s5", "list": "shopping", "text": "زيت زيتون", "done": false}]}"#
            case ("shopping", true):
                json = #"{"items": [{"id": "d1", "list": "shopping", "text": "رز", "done": true}, {"id": "d2", "# +
                    #""list": "shopping", "text": "سكر", "done": true}, {"# +
                    #""id": "d3", "list": "shopping", "text": "شاي", "done": true}]}"#
            case ("tasks", false):
                json = #"{"items": [{"id": "t1", "list": "tasks", "text": "ادفع فاتورة الكهربا", "done": false}, "# +
                    #"{"id": "t2", "list": "tasks", "text": "احجز موعد السيارة", "done": false}]}"#
            default: json = #"{"items": []}"#
            }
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
            try await snap("detail-reminder", lang, BubbleHost(close: {}, content: { close in
                BlockDetailCard(subject: .reminder(reminder, allowRepeat: true),
                                title: ar ? "التذكيرات" : "Reminders", save: { _ in }, delete: {}, dismiss: close)
            }))
            let task = ListItem(id: "t1", list: "tasks", text: ar ? "اتصل بالبنك" : "Call the bank", done: false,
                                due: soon, priority: "high", data: ["repeat": .string("weekly")],
                                createdAt: made, source: "chat")
            try await snap("detail-task", lang, BubbleHost(close: {}, content: { close in
                BlockDetailCard(subject: .item(task, isHabit: false, hasNotes: true),
                                title: ar ? "اليوم" : "Today", save: { _ in }, delete: {}, dismiss: close)
            }))
            let spent = LogEntry(id: "e1", kind: "expense", text: ar ? "غدا" : "Lunch", at: made,
                                 data: ["amount": .number(35), "category": .string("food")], source: "app")
            try await snap("detail-expense", lang, BubbleHost(close: {}, content: { close in
                BlockDetailCard(subject: .entry(spent), title: ar ? "مصروف" : "Expense",
                                save: { _ in }, delete: {}, dismiss: close)
            }))
            try await snap("add-task", lang, BlockAddSheet {
                BlockDetailCard(subject: .item(ListItem.blank(list: "tasks"), isHabit: false, hasNotes: true),
                                title: ar ? "المهام" : "Tasks", isNew: true,
                                draft: BlockDraft(text: ar ? "اشتري هدية" : "Buy a present"),
                                save: { _ in }, dismiss: {})
            })
        }
    }

    /// A day with something on it, and the hub's three kinds, for Today.
    static func todayAnswers(_ lang: AppLang, empty: Bool = false) -> (URLRequest) -> (status: Int, body: Data) {
        let ar = lang == .ar
        let iso = ISO8601DateFormatter()
        func at(_ hours: Double) -> String { iso.string(from: Date().addingTimeInterval(hours * 3600)) }
        let startOfTomorrow = Calendar.current.startOfDay(for: Date()).addingTimeInterval(86_400 + 9 * 3600)
        return { request in
            let path = request.url?.path ?? ""
            let query = request.url?.query ?? ""
            let json: String
            switch path {
            case "/api/kinds": json = kinds
            case "/api/items" where query.contains("list=tasks"):
                json = empty ? #"{"items": [{"id": "t9", "list": "tasks", "# +
                    #""text": "\#(ar ? "موعد الدكتور" : "Doctor's appointment")", "done": false, "# +
                    #""due": "\#(iso.string(from: startOfTomorrow))"}]}"#
                    : #"""
                    {"items": [
                      {"id": "t1", "list": "tasks", "text": "\#(ar ? "اتصل بالبنك" : "Call the bank")", "done": false,
                       "due": "\#(at(2.2))", "priority": "high"},
                      {"id": "t2", "list": "tasks",
                       "text": "\#(ar ? "ادفع فاتورة الكهربا" : "Pay the electricity bill")", "done": false,
                       "due": "\#(at(-1))"},
                      {"id": "t3", "list": "tasks", "text": "\#(ar ? "رتّب الخزانة" : "Tidy the wardrobe")",
                       "done": false}]}
                    """#
            case "/api/schedules":
                json = empty ? #"{"items": []}"# : #"{"items": [{"id": "r1", "kind": "reminder", "# +
                    #""text": "\#(ar ? "خد الدوا" : "Take the pills")", "fire_at": "\#(at(4.5))", "# +
                    #""status": "pending"}]}"#
            case "/api/daily-nudge":
                let agenda = ar ? "يومك مرتّب، بس البنك قبل الضهر أحسن."
                    : "Your day looks fine, but the bank is better before noon."
                json = #"{"kind": "agenda", "text": "\#(agenda)"}"#
            case "/api/hub":
                let cheaper = ar ? "الأرخص آيفون ١٦، والبطارية أحسن بسامسونج."
                    : "The iPhone 16 is cheaper, the Samsung lasts longer."
                let deleteAll = ar ? "أحذف قائمة «رحلة العقبة» كلها؟" : "Delete the whole «Aqaba trip» list?"
                let walk = ar ? "بتحب أذكّرك بالمشي كل يوم الساعة ٦؟" : "Want a reminder to walk every day at 6?"
                json = empty ? #"{"results": [], "drafts": [], "waiting": [], "count": 0}"# : #"""
                {"results": [{"kind": "job", "id": "j1",
                 "title": "\#(ar ? "خلصت: مقارنة الجوالات" : "Done: comparing the phones")",
                              "line": "\#(cheaper)",
                              "at": "\#(at(-0.5))", "actions": ["open", "seen"], "thread": "c1",
                              "parts": [{"type": "compare",
                               "title": "\#(ar ? "آيفون ١٦ ولا سامسونج S24" : "iPhone 16 or Galaxy S24")",
                               "items": ["iPhone 16", "Galaxy S24"],
                                         "rows": [{"label": "\#(ar ? "السعر" : "Price")", "values": ["$799", "$859"],
                                          "best": 0},
                                                  {"label": "\#(ar ? "البطارية" : "Battery")", "values": ["22 h",
                                                   "27 h"], "best": 1}],
                                         "sources": [{"url": "https://www.apple.com/iphone", "site": "apple.com"}]}]}],
                 "drafts": [],
                 "waiting": [{"kind": "question", "id": "c2",
                  "title": "\#(ar ? "بستنّى جوابك" : "Waiting for your answer")",
                              "line": "\#(deleteAll)", "at": "\#(at(-0.1))",
                              "actions": ["yes", "no"], "thread": "c2", "nonce": "n1", "expires_at": "\#(at(0.12))",
                               "destructive": true},
                             {"kind": "suggestion", "id": "s1",
                              "title": "\#(ar ? "فكرة من روتينك" : "An idea from your routine")",
                              "line": "\#(walk)", "at": "\#(at(-3))",
                              "actions": ["accept", "refuse"]}],
                 "count": 3}
                """#
            case "/api/devices":
                json = #"{"items": [{"name": "tv", "label": "TV", "control_type": "switch", "state": "off", "# +
                    #""online": true, "transport": {"kind": "node", "node_id": "n1", "output": "ir"}}]}"#
            case "/api/nodes":
                json = #"{"items": [{"node_id": "n1", "label": "Sandy", "capabilities": ["audio"], "online": true}]}"#
            default: json = #"{"items": []}"#
            }
            return (200, Data(json.utf8))
        }
    }

    func testToday() async throws {
        for lang in [AppLang.ar, .en] {
            for empty in [false, true] {
                StubNetwork.install(Self.todayAnswers(lang, empty: empty))
                try await snap(empty ? "today-empty" : "today", lang, wait: 4, height: empty ? 852 : 1500,
                               state: { state in
                    state.serverFeatures = ServerFeatures(on: ["hub"])
                    state.onboarding.name = lang == .ar ? "نبيل" : "Nabeel"
                }, NavigationStack { TodayView() })
            }
        }
    }

    /// A conversation from today with a comparison asked and answered, as the server keeps it.
    static func chatAnswers(_ lang: AppLang) -> (URLRequest) -> (status: Int, body: Data) {
        let ar = lang == .ar
        let now = ISO8601DateFormatter().string(from: Date())
        let ask = ar ? "قارني بين آيفون ١٦ وسامسونج S24" : "Compare the iPhone 16 and the Galaxy S24"
        let reply = ar
            ? "الاتنين قريبين، بس آيفون أرخص وسامسونج بطاريته أطول.\\n\\n"
                + "| | iPhone 16 | Galaxy S24 |\\n|---|---|---|\\n"
                + "| السعر | 799$ | 859$ |\\n| البطارية | 22 ساعة | 27 ساعة |"
            : "They're close, but the iPhone is cheaper and the Samsung lasts longer.\\n\\n"
                + "| | iPhone 16 | Galaxy S24 |\\n|---|---|---|\\n| Price | $799 | $859 |\\n| Battery | 22 h | 27 h |"
        let longer = ar ? "آيفون أرخص، وسامسونج بطاريته أطول."
            : "The iPhone is cheaper, the Samsung lasts longer."
        let compare = #"""
        {"type": "compare", "title": "\#(ar ? "آيفون ١٦ ولا سامسونج S24" : "iPhone 16 or Galaxy S24")",
         "summary": "\#(longer)",
         "items": ["iPhone 16", "Galaxy S24"],
         "rows": [{"label": "\#(ar ? "السعر" : "Price")", "values": ["$799", "$859"], "best": 0},
                  {"label": "\#(ar ? "البطارية" : "Battery")", "values": ["\#(ar ? "22 ساعة" : "22 h")",
                   "\#(ar ? "27 ساعة" : "27 h")"], "best": 1},
                  {"label": "\#(ar ? "الشاشة" : "Screen")", "values": ["\#(ar ? "6.1 إنش" : "6.1 in")",
                   "\#(ar ? "6.2 إنش" : "6.2 in")"]}],
         "sources": [{"url": "https://www.apple.com/iphone-16", "site": "apple.com"},
          {"url": "https://www.samsung.com/s24", "site": "samsung.com"}]}
        """#
        return { request in
            let path = request.url?.path ?? ""
            let json: String
            switch path {
            case "/api/conversations":
                json = #"{"items": [{"id": "c1", "title": "\#(ar ? "الجوالات" : "Phones")", "updated_at": "\#(now)"}]}"#
            case "/api/conversations/c1":
                json = #"""
                {"title": "x", "messages": [{"role": "user", "text": "\#(ask)"},
                  {"role": "sandy", "text": "\#(reply)", "parts": [\#(compare)]}]}
                """#
            default: json = #"{"items": []}"#
            }
            return (200, Data(json.utf8))
        }
    }

    /// The leftovers given Sandy's look: a table's row and fields, a task's page, the chat
    /// history, the photo and site sheets, the paywall and the developer screen, and the
    /// small name bubbles (a city, a remote button) drawn as their cards.
    func testStockSheets() async throws {
        for lang in [AppLang.ar, .en] {
            let ar = lang == .ar
            StubNetwork.install { request in
                let path = request.url?.path ?? ""
                let json: String
                switch path {
                case "/api/tables":
                    json = #"{"tables": [{"id": "tb1", "name": "مصاريف البيت", "rows": 2, "rev": 1, "version": 1, "# +
                        #""fields": [{"id": "f1", "name": "البند", "type": "text"}, {"# +
                        #""id": "f2", "name": "المبلغ", "type": "number", "unit": "₪"}, {"id": "f3", "# +
                            #""name": "الفئة", "type": "choice", "options": ["أكل", "مواصلات", "بيت"]}, {"# +
                        #""id": "f4", "name": "التاريخ", "type": "date"}, {"id": "f5", "name": "التقييم", "# +
                            #""type": "rating", "max": 5}]}]}"#
                case "/api/scheduled-tasks":
                    json = #"{"tasks": [{"id": "t1", "title": "Gold", "# +
                        #""instructions": "شوف سعر الدهب كل ساعتين وقلّي إذا نزل""# +
                        #", "every_minutes": 120, "status": "running", "next_at": "\#(snapISO(5400))", "# +
                            #""failures": 0, "last_error": "", "last_result": "", "unseen": 0}]}"#
                case "/api/notify/email":
                    json = #"{"address": "", "confirmed": false, "ready": true}"#
                case "/api/scheduled-tasks/t1/results":
                    json = #"{"results": [{"id": "r1", "title": "سعر الدهب", "# +
                        #""body": "الغرام عيار 21 صار 280 شيكل، نزل 3 عن مبارح.""# +
                        #", "at": "\#(snapISO(-3600))", "seen": false}, {"# +
                        #""id": "r2", "title": "سعر الدهب", "body": "ما في تغيير يذكر.", "# +
                            #""at": "\#(snapISO(-3 * 3600))", "seen": true}]}"#
                case "/api/conversations":
                    let now = ISO8601DateFormatter().string(from: Date())
                    let old = snapISO(-9 * 86400)
                    json = """
                    {"items": [{"id": "c1", "title": "\(ar ? "خطة رحلة عمّان" : "Amman trip plan")",
                                "updated_at": "\(now)"},
                               {"id": "c2", "title": "\(ar ? "وصفة المقلوبة" : "Maqluba recipe")",
                                "updated_at": "\(now)"},
                               {"id": "c3", "title": "\(ar ? "مصاريف الشهر" : "This month's spending")",
                                "updated_at": "\(old)"}]}
                    """
                default: json = "{}"
                }
                return (200, Data(json.utf8))
            }
            let tables = TablesStore()
            await tables.load(api: TestClient.make())
            let table = try XCTUnwrap(tables.tables.first)
            try await snap("table-row", lang, TableRowSheet(store: tables, table: table, row: nil))
            try await snap("table-fields", lang, height: 1100, TableSchemaSheet(store: tables, table: table))
            let tasks = ScheduledTasksStore()
            await tasks.load(api: TestClient.make())
            try await snap("task-detail", lang, NavigationStack { ScheduledTaskView(taskId: "t1", store: tasks) })
            try await snap("chat-history", lang, ChatHistorySheet(store: ChatStore()))
            try await snap("photo-add", lang, PhotoAddSheet { _, _, _, _ in nil })
            try await snap("site-add", lang, AddSiteSheet(typed: "", store: BrowserStore()))
            try await snap("paywall", lang, NavigationStack { PaywallView(subs: SubscriptionManager()) })
            try await snap("developer", lang, NavigationStack { DeveloperView() })
            try await snap("name-bubbles", lang, VStack(spacing: Theme.Spacing.lg) {
                RenameCard(heading: LanguageManager.shared.s("weather.change"),
                           placeholder: LanguageManager.shared.s("weather.cityPlaceholder"),
                           current: ar ? "رام الله" : "Ramallah", dismiss: {}, save: { _ in })
                RenameCard(heading: LanguageManager.shared.s("control.ir.learnNew"),
                           placeholder: LanguageManager.shared.s("control.ir.learnPlaceholder"), current: "",
                           note: LanguageManager.shared.s("control.ir.learnAlertHint"),
                           actionTitle: LanguageManager.shared.s("control.ir.learnStart"), dismiss: {}, save: { _ in })
                ConfirmCard(title: LanguageManager.shared.s("account.reset.confirm"),
                            note: LanguageManager.shared.s("account.reset.warn"),
                            action: LanguageManager.shared.s("account.reset"), dismiss: {}, run: {})
            }
            .padding(Theme.Spacing.lg)
            .frame(maxHeight: .infinity, alignment: .top))
        }
    }

    func testChat() async throws {
        for lang in [AppLang.ar, .en] {
            let keys = UserDefaults.standard.dictionaryRepresentation().keys
            for key in keys where key.hasPrefix("sandy_current_conv.") {
                UserDefaults.standard.removeObject(forKey: key)
            }
            StubNetwork.install(Self.chatAnswers(lang))
            try await snap("chat", lang, wait: 4, NavigationStack { ChatView() })
        }
    }

    func testImageViewer() async throws {
        let picture = UIGraphicsImageRenderer(size: CGSize(width: 600, height: 600)).image { ctx in
            UIColor.systemTeal.setFill()
            ctx.fill(CGRect(x: 0, y: 0, width: 600, height: 600))
            UIColor.systemOrange.setFill()
            ctx.cgContext.fillEllipse(in: CGRect(x: 150, y: 150, width: 300, height: 300))
        }
        for lang in [AppLang.ar, .en] {
            try await snap("image-viewer", lang, ImageViewer(image: picture))
        }
    }

    /// Three items scroll sideways; a result opened from Today draws the same card; a job running.
    func testCompareAndJob() async throws {
        for lang in [AppLang.ar, .en] {
            let ar = lang == .ar
            let three = try XCTUnwrap(ChatPart.list(try JSONSerialization.jsonObject(with: Data(#"""
            [{"type": "compare", "title": "\#(ar ? "تلات لابتوبات للشغل" : "Three laptops for work")",
              "summary": "\#(ar ? "ماك بوك أخف، وثينك باد أرخص." : "The MacBook is lighter, the ThinkPad is cheaper.")",
              "items": ["MacBook Air", "ThinkPad X1", "Dell XPS 13"],
              "rows": [{"label": "\#(ar ? "السعر" : "Price")", "values": ["$1099", "$999", "$1199"], "best": 1},
                       {"label": "\#(ar ? "الوزن" : "Weight")", "values": ["1.24 kg", "1.12 kg", "1.19 kg"], "best": 1},
                       {"label": "\#(ar ? "البطارية" : "Battery")", "values": ["18 h", "15 h", "13 h"], "best": 0}],
              "sources": [{"url": "https://www.apple.com/macbook-air", "site": "apple.com"},
               {"url": "https://www.lenovo.com/x1", "site": "lenovo.com"}]}]
            """#.utf8))).compare)
            let jobTitle = ar ? "أسعار اللابتوبات" : "Laptop prices"
            let jobLine = ar ? "عم دوّر على أسعار ثينك باد…" : "Looking up ThinkPad prices…"
            let job = #"{"job": {"id": "j1", "title": "\#(jobTitle)", "status": "running", "steps": 3, "# +
                #""line": "\#(jobLine)"}}"#
            StubNetwork.install { _ in (200, Data(job.utf8)) }
            try await snap("compare-three", lang, ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    CompareCard(compare: three)
                    JobCard(id: "j1")
                }
                .padding()
            })
            let page = Self.todayAnswers(lang)(URLRequest(url: URL(fileURLWithPath: "/api/hub"))).body
            let hub = try JSONDecoder().decode(HubPage.self, from: page)
            try await snap("today-result", lang, BubbleHost(close: {}, content: { close in
                HubResultCard(item: hub.results[0], dismiss: close)
            }))
        }
    }
}

/// A moment `seconds` from now, as the server writes it.
private func snapISO(_ seconds: TimeInterval) -> String {
    ISO8601DateFormatter().string(from: Date().addingTimeInterval(seconds))
}
