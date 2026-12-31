import XCTest

/// The things he does most, walked by hand on the signed-in app: ask, call, a list, a device, a
/// reminder; and the first screen of someone who has nothing in it yet. The server's answers are
/// the test's own (`StagedAnswers`).
final class WalkTests: XCTestCase {
    private var app = XCUIApplication()

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// A walk that stopped leaves what was on the screen, seen and read out, beside the pictures of
    /// `ScreenSnapshots` (`SANDY_SNAPS`).
    override func tearDown() {
        if let folder = ProcessInfo.processInfo.environment["SANDY_SNAPS"], (testRun?.failureCount ?? 0) > 0 {
            let file = URL(fileURLWithPath: folder).appendingPathComponent("walk-\(Int(Date().timeIntervalSince1970))")
            try? XCUIScreen.main.screenshot().pngRepresentation.write(to: file.appendingPathExtension("png"))
            try? app.debugDescription.write(to: file.appendingPathExtension("txt"), atomically: true, encoding: .utf8)
        }
        super.tearDown()
    }

    // MARK: - The walks

    @MainActor
    func testAskingFromToday() {
        open(Self.home)
        let ask = app.textFields["ask"].exists ? app.textFields["ask"] : app.textViews["ask"]
        XCTAssertTrue(ask.waitForExistence(timeout: 20), "no field on Today")
        ask.tap()
        ask.typeText("What is on today")
        // The field's own button; the keyboard's key goes by the same name.
        app.buttons.matching(NSPredicate(format: "identifier == 'send' AND label == 'Send'")).firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Only the bank at four."].waitForExistence(timeout: 20),
                      "her answer is not in the chat")
    }

    @MainActor
    func testTheKeyboardsSendAsksToo() {
        open(Self.home)
        let ask = app.textFields["ask"].exists ? app.textFields["ask"] : app.textViews["ask"]
        XCTAssertTrue(ask.waitForExistence(timeout: 20))
        ask.tap()
        ask.typeText("What is on today\n")
        XCTAssertTrue(app.staticTexts["Only the bank at four."].waitForExistence(timeout: 20),
                      "the keyboard's send did not send")
    }

    @MainActor
    func testACallIsOneTapAwayAndCloses() {
        open(Self.home)
        let talk = app.buttons["talk"].firstMatch
        XCTAssertTrue(talk.waitForExistence(timeout: 20), "no way to call on Today")
        talk.tap()
        answerTheSystem()
        let close = app.buttons["Minimize the call"].firstMatch
        XCTAssertTrue(close.waitForExistence(timeout: 20), "the call's screen did not open")
        close.tap()
        XCTAssertTrue(app.tabBars.buttons["Today"].waitForExistence(timeout: 10))
    }

    @MainActor
    func testAddingToAListFromToday() {
        open(Self.home)
        tap("Shopping")
        let add = app.textFields["add"]
        XCTAssertTrue(add.waitForExistence(timeout: 20), "no line to add with")
        XCTAssertTrue(app.staticTexts["Milk"].exists || app.buttons["Milk"].exists, "his list did not come")
        add.tap()
        add.typeText("Bread\n")
        XCTAssertTrue(anything("Bread").waitForExistence(timeout: 10), "what he added is not in the list")
    }

    @MainActor
    func testTurningADeviceOnFromHome() {
        open(Self.home)
        app.tabBars.buttons["Home"].tap()
        let lamp = app.switches["device.lamp"].firstMatch
        XCTAssertTrue(lamp.waitForExistence(timeout: 20), "the lamp has no switch at home")
        XCTAssertEqual(lamp.value as? String, "0")
        // The row holds the switch itself: the tap goes on that.
        let knob = lamp.switches.firstMatch
        if knob.exists { knob.tap() } else { lamp.tap() }
        let on = expectation(for: NSPredicate(format: "value == '1'"), evaluatedWith: lamp)
        wait(for: [on], timeout: 10)
    }

    @MainActor
    func testAddingAReminderFromToday() {
        open(Self.home)
        tap("Reminders")
        let add = app.navigationBars.buttons["Add"]
        XCTAssertTrue(add.waitForExistence(timeout: 20), "no way to add a reminder")
        add.tap()
        let save = app.buttons["cardMain"]
        XCTAssertTrue(save.waitForExistence(timeout: 10))
        let words = app.textFields.firstMatch.exists ? app.textFields.firstMatch : app.textViews.firstMatch
        words.tap()
        words.typeText("Water the plant")
        save.tap()
        XCTAssertTrue(anything("Water the plant").waitForExistence(timeout: 10), "the reminder is not on its day")
    }

    /// Nothing of his is there yet: three things to start with, and the page of everything she does.
    @MainActor
    func testTheFirstVisitShowsWhereToStart() {
        open(Self.empty)
        XCTAssertTrue(app.staticTexts["Start here"].waitForExistence(timeout: 20), "a first visit has nowhere to start")
        anything("See all I can do").tap()
        let focus = anything("Focus time")
        XCTAssertTrue(focus.waitForExistence(timeout: 10))
        focus.tap()
        XCTAssertTrue(app.buttons["Try it now"].waitForExistence(timeout: 10), "a thing she does cannot be tried")
    }

    // MARK: - The app and its server

    /// The app signed in, in English, answered by `server`.
    @MainActor
    private func open(_ server: [String: String]) {
        app = XCUIApplication()
        app.launchArguments = ["-sandy_lang", "en", "-today.used", "NO"]
        let answers = Self.everyone.merging(server) { _, new in new }
        app.launchEnvironment["SANDY_ANSWERS"] = (try? JSONEncoder().encode(answers))
            .flatMap { String(data: $0, encoding: .utf8) }
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["Today"].waitForExistence(timeout: 30), "the app did not open signed in")
        answerTheSystem()
    }

    /// The system's own question (notifications, the microphone), when it asks.
    @MainActor
    private func answerTheSystem() {
        let alert = XCUIApplication(bundleIdentifier: "com.apple.springboard").alerts.firstMatch
        guard alert.waitForExistence(timeout: 5) else { return }
        for title in ["Allow", "OK"] where alert.buttons[title].exists { return alert.buttons[title].tap() }
    }

    /// One of the four ways in under the field, once it is there.
    @MainActor
    private func tap(_ way: String) {
        XCTAssertTrue(app.buttons[way].firstMatch.waitForExistence(timeout: 20), "no «\(way)» on Today")
        app.buttons[way].firstMatch.tap()
    }

    /// A row by its words, whatever kind of element it came out as.
    @MainActor
    private func anything(_ words: String) -> XCUIElement {
        app.descendants(matching: .any)
            .matching(NSPredicate(format: "label == %@ OR label BEGINSWITH %@", words, words + ","))
            .firstMatch
    }

    private static let everyone = [
        "GET /api/onboarding": #"{"done": true, "consent_needed": false, "name": "Nabeel"}"#,
        "GET /api/kinds": #"""
        {"kinds": [
          {"name": "shopping", "block": "list", "labels": {"ar": "التسوق", "en": "Shopping"}, "icon": "cart.fill"},
          {"name": "tasks", "block": "list", "labels": {"ar": "المهام", "en": "Tasks"}, "icon": "checklist"}]}
        """#,
    ]

    private static let empty = [String: String]()

    private static func lamp(_ state: String) -> String {
        #"""
        {"items": [{"name": "lamp", "label": "Desk lamp", "room": "", "control_type": "switch",
                    "state": "\#(state)", "online": true,
                    "transport": {"kind": "node", "node_id": "n1", "output": "relay"}}]}
        """#
    }

    private static let home = [
        "GET /api/items?list=shopping":
            #"{"items": [{"id": "s1", "list": "shopping", "text": "Milk", "done": false}]}"#,
        "GET /api/items?list=tasks":
            #"{"items": [{"id": "t1", "list": "tasks", "text": "Tidy the wardrobe", "done": false}]}"#,
        "GET /api/devices": lamp("off"),
        "after POST /api/devices/lamp/control": (try? JSONEncoder().encode(["GET /api/devices": lamp("on")]))
            .flatMap { String(data: $0, encoding: .utf8) } ?? "",
        "GET /api/nodes": #"{"items": [{"node_id": "n1", "label": "Plug", "online": true, "capabilities": []}]}"#,
        "POST /api/devices/lamp/control": #"{"ok": true, "state": "on"}"#,
        "POST /api/agent/stream": """
        data: {"text": "Only the bank at four."}

        data: {"done": true, "reply": "Only the bank at four.", "conversation_id": "c1"}


        """,
    ]
}
