import SwiftUI
import XCTest
@testable import SandyApp

/// The detail sheets, Today, the stock sheets and the chat, drawn like the others.
extension ScreenSnapshots {
    /// The one detail card, in the sheet it opens in, for a reminder, a task and an expense.
    func testDetailSheets() async throws {
        let iso = ISO8601DateFormatter()
        let soon = iso.string(from: Date().addingTimeInterval(2 * 3600 + 600))
        let made = iso.string(from: Date().addingTimeInterval(-3 * 3600))
        for lang in [AppLang.ar, .en] {
            StubNetwork.install(Self.lifeAnswers)
            let ar = lang == .ar
            let reminder = ScheduleItem(id: "r1", kind: "reminder", text: ar ? "خد الدوا" : "Take the pills",
                                        fireAt: soon, recurrence: "FREQ=DAILY", status: "pending",
                                        payload: ["important": .bool(true)], createdAt: made, source: "voice")
            try await snap("detail-reminder", lang, FittedSheet {
                BlockDetailCard(subject: .reminder(reminder, allowRepeat: true),
                                title: ar ? "التذكيرات" : "Reminders", save: { _ in }, delete: {}, dismiss: {})
            })
            let task = ListItem(id: "t1", list: "tasks", text: ar ? "اتصل بالبنك" : "Call the bank", done: false,
                                due: soon, priority: "high", data: ["repeat": .string("weekly")],
                                createdAt: made, source: "chat")
            try await snap("detail-task", lang, FittedSheet {
                BlockDetailCard(subject: .item(task, isHabit: false, hasNotes: true),
                                title: ar ? "اليوم" : "Today", save: { _ in }, delete: {}, dismiss: {})
            })
            let spent = LogEntry(id: "e1", kind: "expense", text: ar ? "غدا" : "Lunch", at: made,
                                 data: ["amount": .number(35), "category": .string("food")], source: "app")
            try await snap("detail-expense", lang, FittedSheet {
                BlockDetailCard(subject: .entry(spent), title: ar ? "مصروف" : "Expense",
                                save: { _ in }, delete: {}, dismiss: {})
            })
            let abroad = LogEntry(id: "e3", kind: "expense", text: ar ? "تكسي" : "Taxi", at: made,
                                  data: ["amount": .number(72), "currency": .string("ILS"), "paid": .number(20),
                                         "paid_currency": .string("USD"), "rate": .number(3.6)], source: "chat")
            try await snap("detail-expense-abroad", lang, FittedSheet {
                BlockDetailCard(subject: .entry(abroad), title: ar ? "مصروف" : "Expense",
                                save: { _ in }, delete: {}, dismiss: {})
            })
            try await snap("add-expense", lang, BlockAddSheet {
                BlockDetailCard(subject: .entry(LogEntry.blank(kind: "expense")), title: ar ? "مصروف" : "Expense",
                                isNew: true, save: { _ in }, dismiss: {})
            })
            let bought: [JSONValue] = [
                .object(["name": .string(ar ? "تونة قطع" : "Tuna chunks"), "qty": .number(3), "price": .number(59.25)]),
                .object(["name": .string(ar ? "خل" : "Vinegar"), "qty": .number(1), "price": .number(4.25)]),
                .object(["name": .string(ar ? "جبنة بيضا" : "White cheese"), "qty": .number(390), "unit": .string("g"),
                         "price": .number(16.36)]),
                .object(["name": .string(""), "price": .number(26.59)])]
            let receipt = LogEntry(id: "e2", kind: "expense", text: ar ? "سوق الحارة" : "Corner Market", at: made,
                                   data: ["amount": .number(110.95), "category": .string("food"),
                                          "lines": .array(bought), "lines_rest": .number(4.5),
                                          "tax": .number(9.2)], source: "chat")
            try await snap("detail-receipt", lang, FittedSheet {
                BlockDetailCard(subject: .entry(receipt), title: ar ? "مصروف" : "Expense",
                                save: { _ in }, delete: {}, dismiss: {})
            })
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
                try await snap(empty ? "today-empty" : "today", lang, wait: 4, state: { state in
                    state.serverFeatures = ServerFeatures(on: ["hub"])
                    state.onboarding.name = lang == .ar ? "نبيل" : "Nabeel"
                }, NavigationStack { TodayView() })
            }
            StubNetwork.install(Self.todayAnswers(lang))
            let day = DayStore()
            await day.tasks.load(api: TestClient.make())
            await day.reminders.load(api: TestClient.make())
            try await snap("whole-day", lang, NavigationStack { WholeDayPage(day: day) })
            // The first time: nothing of his anywhere yet.
            StubNetwork.install { _ in (200, Data(#"{"items": []}"#.utf8)) }
            for key in [TodayView.hasHomeKey, TodayView.hasRobotKey, TodayView.usedKey] {
                UserDefaults.standard.removeObject(forKey: key)
            }
            try await snap("today-first", lang, wait: 4, state: { $0.onboarding.name = lang == .ar ? "نبيل" : "Nabeel" },
                           NavigationStack { TodayView() })
            try await snap("everything", lang, height: 2000, state: {
                $0.serverFeatures = ServerFeatures(on: ["people", "tables", "boards", "hub", "browser", "connections"])
            }, NavigationStack { EverythingView() })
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

    /// A table's row and fields, a task's page, the chat
    /// history, the photo and site sheets, the paywall and the developer screen, and the
    /// small name cards (a city, a remote button).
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
                case "/api/usage":
                    json = #"{"state": "near", "share": 0.83, "renews_on": "2027-01-01", "by": ["# +
                        #"{"kind": "voice", "share": 0.7}, {"kind": "chat", "share": 0.3}]}"#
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
            try await snap("chat-history", lang, NavigationStack { ChatHistoryPage(store: ChatStore()) })
            try await snap("photo-add", lang, PhotoAddSheet { _, _, _, _ in nil })
            try await snap("site-add", lang, AddSiteSheet(typed: "", store: BrowserStore()))
            try await snap("paywall", lang, NavigationStack { PaywallView(subs: SubscriptionManager()) })
            try await snap("developer", lang, NavigationStack { DeveloperView() })
            try await snap("usage", lang, NavigationStack { UsageView() })
            try await snap("name-cards", lang, VStack(spacing: Theme.Spacing.lg) {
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
            try await snap("chat", lang, wait: 4, NavigationStack { ChatView(store: ChatStore()) })
            StubNetwork.install { _ in (200, Data(#"{"items": []}"#.utf8)) }
            try await snap("chat-first", lang, wait: 4, NavigationStack { ChatView(store: ChatStore()) })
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
            try await snap("today-result", lang, FittedSheet {
                HubResultCard(item: hub.results[0], dismiss: {})
            })
        }
    }
}
