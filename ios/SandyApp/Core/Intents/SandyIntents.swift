import AppIntents
import Foundation

// كل نية بتنشئ APIClient خاص (التوكن من الـKeychain) فبتشتغل بمعزل عن واجهة التطبيق.

enum IntentAPI {
    static func make() throws -> APIClient {
        // نفس مصدر التطبيق حتى الاختصارات تتبع أي تغيير للخادم.
        let api = APIClient(baseURL: Backend.currentURL)
        guard api.token != nil else { throw SandyIntentError.notSignedIn }
        return api
    }

    static var isArabic: Bool {
        Locale.current.language.languageCode?.identifier == "ar"
    }

    static func say(_ ar: String, _ en: String, _ parts: String...) -> LocalizedStringResource {
        LocalizedStringResource(stringLiteral: said(isArabic, ar, en, parts))
    }

    static func dialog(_ ar: String, _ en: String, _ parts: String...) -> IntentDialog {
        IntentDialog(stringLiteral: said(isArabic, ar, en, parts))
    }

    /// What was added, said as it is: with no internet it waits on the phone.
    @MainActor
    static func added(_ ar: String, _ en: String, _ parts: String...) -> IntentDialog {
        IntentDialog(stringLiteral: addedText(ar, en, parts))
    }

    @MainActor
    static func addedText(_ ar: String, _ en: String, _ parts: [String] = []) -> String {
        guard !Outbox.shared.isEmpty else { return said(isArabic, ar, en, parts) }
        return said(isArabic, "ما في نت هلأ. حفظتها عالجوال وبتوصل لساندي لما يرجع.",
                    "There's no internet now. It's kept on the phone and reaches Sandy when it's back.")
    }
}

enum SandyIntentError: Error, CustomLocalizedStringResourceConvertible {
    case notSignedIn
    case commandNotSupported(String)
    case buttonNotLearned(String, String)
    case notReached(String)
    case notConnected(String)

    var localizedStringResource: LocalizedStringResource {
        switch self {
        case .notSignedIn:
            return IntentAPI.say("افتح ساندي وسجّل دخول أول.",
                                 "Open Sandy and sign in first.")
        case .commandNotSupported(let device):
            return IntentAPI.say("%@ ما بيقبل هالأمر.",
                                 "%@ doesn't support that command.", device)
        case .buttonNotLearned(let button, let device):
            return IntentAPI.say("زر %@ مش متعلّم على %@ بعد.",
                                 "The %@ button isn't learned on %@ yet.", button, device)
        case .notReached(let device):
            return IntentAPI.say("الأمر ما وصل لـ%@. جرّب كمان شوي.",
                                 "That didn't reach %@. Try again in a moment.", device)
        case .notConnected(let device):
            return IntentAPI.say("%@ مش متّصل هلّق، فما بعتّله الأمر.",
                                 "%@ isn't connected right now, so nothing was sent.", device)
        }
    }
}

/// What Siri says when the server refuses: its own sentence (agree in the app first, the day's
/// limit), not the system's «something went wrong».
extension APIError: CustomLocalizedStringResourceConvertible {
    var localizedStringResource: LocalizedStringResource { LocalizedStringResource(stringLiteral: message) }
}

// MARK: - النوايا

struct AddTaskIntent: AppIntent {
    static var title: LocalizedStringResource = "Add Task"
    static var description = IntentDescription("Add a new task to Sandy.")

    @Parameter(title: "Task") var text: String

    static var parameterSummary: some ParameterSummary { Summary("Add task \(\.$text)") }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let api = try IntentAPI.make()
        try await api.addItem(list: "tasks", text: text)
        return .result(dialog: await IntentAPI.added("ضفت المهمة: %@", "Added task: %@", text))
    }
}

struct AddReminderIntent: AppIntent {
    static var title: LocalizedStringResource = "Add Reminder"
    static var description = IntentDescription("Add a timed reminder to Sandy.")

    @Parameter(title: "Reminder") var text: String
    @Parameter(title: "Date") var date: Date

    static var parameterSummary: some ParameterSummary {
        Summary("Remind me to \(\.$text) on \(\.$date)")
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        try await Self.add(api: try IntentAPI.make(), text: text, at: date)
        return .result(dialog: await IntentAPI.added("ضفت التذكير: %@", "Added reminder: %@", text))
    }

    /// Sent under the phone's own id, and rung on the phone under that id like any reminder
    /// (the server leaves a reminder to the phone that schedules it).
    @MainActor
    static func add(api: APIClient, text: String, at date: Date) async throws {
        let id = ClientID.make()
        try await api.addSchedule(id: id, text: text, at: date)
        SchedulesStore.addedElsewhere(ScheduleItem(id: id, kind: "reminder", text: text,
                                                   fireAt: ISO8601DateFormatter().string(from: date),
                                                   recurrence: "", status: "pending"),
                                      userId: api.currentUserId)
    }
}

struct AddHabitIntent: AppIntent {
    static var title: LocalizedStringResource = "Add Habit"
    static var description = IntentDescription("Add a new habit to Sandy.")

    @Parameter(title: "Habit") var name: String

    static var parameterSummary: some ParameterSummary { Summary("Add habit \(\.$name)") }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let api = try IntentAPI.make()
        try await api.addItem(list: "habits", text: name)
        return .result(dialog: await IntentAPI.added("ضفت العادة: %@", "Added habit: %@", name))
    }
}

struct AddExpenseIntent: AppIntent {
    static var title: LocalizedStringResource = "Add Expense"
    static var description = IntentDescription("Log an expense in Sandy.")

    @Parameter(title: "Amount") var amount: Double
    @Parameter(title: "Note") var note: String?

    static var parameterSummary: some ParameterSummary {
        Summary("Log expense \(\.$amount)")
    }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let api = try IntentAPI.make()
        // The server needs some text; an expense said with no note is just «مصروف».
        let label = note.flatMap { $0.isEmpty ? nil : $0 } ?? (said(IntentAPI.isArabic, "مصروف", "Expense"))
        try await api.addEntry(kind: "expense", text: label, data: ["amount": .number(amount)])
        return .result(dialog: await IntentAPI.added("سجّلت مصروف بمبلغ %@", "Logged expense: %@", "\(amount)"))
    }
}

struct AddJournalIntent: AppIntent {
    static var title: LocalizedStringResource = "Add Journal Note"
    static var description = IntentDescription("Add a note to your Sandy journal.")

    @Parameter(title: "Journal note") var text: String

    static var parameterSummary: some ParameterSummary { Summary("Add journal note \(\.$text)") }

    func perform() async throws -> some IntentResult & ProvidesDialog {
        let api = try IntentAPI.make()
        try await api.addEntry(kind: "journal", text: text)
        return .result(dialog: await IntentAPI.added("ضفت الخاطرة بدفترك.", "Added to your journal."))
    }
}

// MARK: - مزوّد الاختصارات

struct SandyShortcuts: AppShortcutsProvider {
    // حد أبل: عشرة اختصارات بالكثير لكل تطبيق — هون صاروا عشرة.
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: AskSandyIntent(),
                    phrases: ["اسأل ساندي في \(.applicationName)",
                              "اسأل \(.applicationName)",
                              "Ask \(.applicationName)",
                              "Ask \(.applicationName) a question"],
                    shortTitle: "Ask Sandy", systemImageName: "questionmark.bubble")
        AppShortcut(intent: AddTaskIntent(),
                    phrases: ["أضف مهمة في \(.applicationName)",
                              "Add a task in \(.applicationName)"],
                    shortTitle: "Add Task", systemImageName: "checklist")
        AppShortcut(intent: AddReminderIntent(),
                    phrases: ["أضف تذكير في \(.applicationName)",
                              "Add a reminder in \(.applicationName)"],
                    shortTitle: "Add Reminder", systemImageName: "bell")
        AppShortcut(intent: AddHabitIntent(),
                    phrases: ["أضف عادة في \(.applicationName)",
                              "Add a habit in \(.applicationName)"],
                    shortTitle: "Add Habit", systemImageName: "flame")
        AppShortcut(intent: AddExpenseIntent(),
                    phrases: ["سجّل مصروف في \(.applicationName)",
                              "Log an expense in \(.applicationName)"],
                    shortTitle: "Add Expense", systemImageName: "creditcard")
        AppShortcut(intent: AddJournalIntent(),
                    phrases: ["أضف خاطرة في \(.applicationName)",
                              "Add a journal note in \(.applicationName)"],
                    shortTitle: "Add Journal Note", systemImageName: "book.closed")
        AppShortcut(intent: ControlDeviceIntent(command: .on),
                    phrases: ["شغّل \(\.$device) في \(.applicationName)",
                              "Turn on \(\.$device) in \(.applicationName)"],
                    shortTitle: "Turn On", systemImageName: "power")
        AppShortcut(intent: ControlDeviceIntent(command: .off),
                    phrases: ["طفّي \(\.$device) في \(.applicationName)",
                              "Turn off \(\.$device) in \(.applicationName)"],
                    shortTitle: "Turn Off", systemImageName: "power.circle")
        AppShortcut(intent: ControlDeviceIntent(command: .open),
                    phrases: ["افتح \(\.$device) في \(.applicationName)",
                              "Open \(\.$device) in \(.applicationName)"],
                    shortTitle: "Open", systemImageName: "curtains.open")
        AppShortcut(intent: ControlDeviceIntent(command: .close),
                    phrases: ["سكّر \(\.$device) في \(.applicationName)",
                              "Close \(\.$device) in \(.applicationName)"],
                    shortTitle: "Close", systemImageName: "curtains.closed")
    }
}
