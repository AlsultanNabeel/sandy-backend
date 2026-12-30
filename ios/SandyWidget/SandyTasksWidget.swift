// ويدجت المهام: زر ✓ بيكمّل المهمة بلا ما يفتح التطبيق. المفاتيح تحت لازم تطابق
// WidgetData و SharedAuth و Keychain بالتطبيق.

import AppIntents
import Security
import SwiftUI
import WidgetKit

// MARK: - الكاش المشترك

private enum TaskKeys {
    static let openTasks = "open_tasks"          // SandyApp/Widgets/WidgetData.swift
    static let activeTasks = "active_tasks"
    static let keychainService = "com.sandy.app" // SandyApp/Core/Auth/Keychain.swift
    static let keychainAccount = "auth.token"
    static let baseURL = "share_base_url"        // SandyApp/Core/Shared/SharedAuth.swift
    /// نفس الافتراضي بـ SandyApp/Core/Networking/Backend.swift.
    static let defaultURL = "https://sandy-robot-3da0693d32f7.herokuapp.com"
}

struct WidgetTask: Codable, Hashable, Identifiable {
    let id: String
    let text: String
    var priority: String?
}

enum WidgetTaskCache {
    static var store: UserDefaults? { UserDefaults(suiteName: SandyLinks.appGroup) }

    static func load() -> [WidgetTask] {
        guard let data = store?.data(forKey: TaskKeys.openTasks),
              let rows = try? JSONDecoder().decode([WidgetTask].self, from: data) else { return [] }
        return rows
    }

    static func save(_ tasks: [WidgetTask]) {
        if let data = try? JSONEncoder().encode(tasks) {
            store?.set(data, forKey: TaskKeys.openTasks)
        }
    }

    /// متفائلًا؛ بيرجّع المكان حتى نرجّعها لو فشل الخادم.
    static func remove(_ id: String) -> (task: WidgetTask, index: Int)? {
        var all = load()
        guard let i = all.firstIndex(where: { $0.id == id }) else { return nil }
        let t = all.remove(at: i)
        save(all)
        adjustCount(-1)
        return (t, i)
    }

    static func restore(_ task: WidgetTask, at index: Int) {
        var all = load()
        guard !all.contains(where: { $0.id == task.id }) else { return }
        all.insert(task, at: min(index, all.count))
        save(all)
        adjustCount(1)
    }

    /// حتى عدّاد ويدجت ساندي الأساسي يضل متّسق.
    private static func adjustCount(_ delta: Int) {
        let n = store?.integer(forKey: TaskKeys.activeTasks) ?? 0
        store?.set(max(0, n + delta), forKey: TaskKeys.activeTasks)
    }

    static var isArabic: Bool { WidgetLanguage.isArabic }

    /// Open tasks in all, as the app last counted them (the widget's ✓ keeps it in step).
    static var activeCount: Int { store?.integer(forKey: TaskKeys.activeTasks) ?? 0 }

    /// نفس عنصر الـKeychain اللي بيكتبه التطبيق.
    static var token: String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: TaskKeys.keychainService,
            kSecAttrAccount as String: TaskKeys.keychainAccount,
            kSecAttrAccessGroup as String: SandyLinks.appGroup,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data,
              let t = String(data: data, encoding: .utf8), !t.isEmpty else { return nil }
        return t
    }

    static var baseURL: String {
        let s = store?.string(forKey: TaskKeys.baseURL) ?? ""
        return s.isEmpty ? TaskKeys.defaultURL : s
    }
}

// MARK: - النيّة: كمّل مهمة

/// بتشيل المهمة من الكاش فورًا وبتبعت PATCH؛ لو فشل بترجّعها مكانها.
/// Declared the same in `SandyApp/Core/Intents/CompleteTaskIntent.swift` (KEEP the title and
/// parameter identical): as a `LiveActivityIntent` the system runs the app's, which also takes
/// the task's notification away; this body runs only when the app cannot be launched for it.
struct CompleteTaskIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Complete task"
    static let description = IntentDescription("Marks a Sandy task as done.")
    static let isDiscoverable = false
    /// Which app this is, said to the server as `X-Sandy-App`. Must equal `AppInfo.wire` in
    /// the app (the widget cannot see it); a test holds them equal.
    static let wire = 2

    @Parameter(title: "Task ID")
    var taskId: String

    init() {}

    init(taskId: String) {
        self.taskId = taskId
    }

    func perform() async throws -> some IntentResult {
        guard let removed = WidgetTaskCache.remove(taskId) else { return .result() }
        await WidgetCenter.shared.reloadTimelines(ofKind: SandyTasksWidget.kind)

        let ok = await Self.markDone(taskId)
        if !ok {
            WidgetTaskCache.restore(removed.task, at: removed.index)
        }
        // ويدجت ساندي الأساسي يحدّث عدّاده كمان.
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }

    /// نفس نداء التطبيق (setTaskDone).
    private static func markDone(_ id: String) async -> Bool {
        guard let token = WidgetTaskCache.token,
              let safe = id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
              let url = URL(string: WidgetTaskCache.baseURL + "/api/items/" + safe) else { return false }
        var req = URLRequest(url: url)
        req.httpMethod = "PATCH"
        req.timeoutInterval = 15
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue(String(wire), forHTTPHeaderField: "X-Sandy-App")
        // The tap's own id: the same tap reaching the server twice ticks a repeating task once.
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["done": true, "tick": UUID().uuidString])
        guard let (_, resp) = try? await URLSession.shared.data(for: req),
              let http = resp as? HTTPURLResponse else { return false }
        return (200..<300).contains(http.statusCode)
    }
}

// MARK: - الخطّ الزمني

struct SandyTasksEntry: TimelineEntry {
    let date: Date
    /// As many as the biggest size shows; a smaller one takes its first.
    let tasks: [WidgetTask]
    let total: Int
    let signedIn: Bool
    var isArabic: Bool = true

    static let most = 8
}

struct SandyTasksProvider: TimelineProvider {
    func placeholder(in context: Context) -> SandyTasksEntry {
        SandyTasksEntry(date: Date(),
                        tasks: WidgetLanguage.isArabic
                            ? [WidgetTask(id: "1", text: "مهمة"), WidgetTask(id: "2", text: "مهمة تانية"),
                               WidgetTask(id: "3", text: "مهمة تالتة")]
                            : [WidgetTask(id: "1", text: "A task"), WidgetTask(id: "2", text: "Another task"),
                               WidgetTask(id: "3", text: "A third task")],
                        total: 3, signedIn: true)
    }

    func getSnapshot(in context: Context, completion: @escaping (SandyTasksEntry) -> Void) {
        completion(context.isPreview ? placeholder(in: context) : current())
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<SandyTasksEntry>) -> Void) {
        // التطبيق بيطلب reload مع كل تغيير؛ احتياط كل ساعة.
        let next = Date().addingTimeInterval(3600)
        completion(Timeline(entries: [current()], policy: .after(next)))
    }

    private func current() -> SandyTasksEntry {
        let all = WidgetTaskCache.load()
        return SandyTasksEntry(date: Date(),
                               tasks: Array(all.prefix(SandyTasksEntry.most)),
                               // The cache holds ten rows; the app keeps the real count.
                               total: max(WidgetTaskCache.activeCount, all.count),
                               signedIn: WidgetTaskCache.token != nil,
                               isArabic: WidgetTaskCache.isArabic)
    }
}

// MARK: - الواجهة

struct SandyTasksWidgetView: View {
    var entry: SandyTasksEntry
    @Environment(\.widgetFamily) private var family

    private var ar: Bool { entry.isArabic }
    private var locale: Locale { Locale(identifier: ar ? "ar" : "en") }

    private func number(_ n: Int) -> String {
        let f = NumberFormatter()
        f.locale = locale
        return f.string(from: NSNumber(value: n)) ?? String(n)
    }

    private var onLockScreen: Bool {
        family == .accessoryCircular || family == .accessoryRectangular || family == .accessoryInline
    }

    var body: some View {
        content
            .environment(\.locale, locale)
            .environment(\.layoutDirection, ar ? .rightToLeft : .leftToRight)
            // A tap outside the buttons opens his tasks.
            .widgetURL(SandyLinks.tasksList)
            .containerBackground(for: .widget) { onLockScreen ? Color.clear : Theme.Colors.home }
    }

    @ViewBuilder
    private var content: some View {
        switch family {
        case .accessoryCircular:    circular
        case .accessoryRectangular: rectangular
        case .accessoryInline:      inline
        default:                    list
        }
    }

    // MARK: الشاشة الرئيسية

    private var list: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if !entry.signedIn {
                Spacer(minLength: 0)
                Text(signIn).font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
                Spacer(minLength: 0)
            } else if entry.tasks.isEmpty {
                Spacer(minLength: 0)
                Label(allDone, systemImage: "checkmark")
                    .font(Theme.Typography.strong)
                    .foregroundStyle(Theme.Colors.ice)
                Spacer(minLength: 0)
            } else {
                ForEach(entry.tasks.prefix(family == .systemLarge ? SandyTasksEntry.most : 3)) { task in
                    WidgetTaskRow(task: task, isArabic: ar)
                }
                Spacer(minLength: 0)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var signIn: String { ar ? "افتح ساندي وسجّل دخول" : "Open Sandy and sign in" }
    private var allDone: String { ar ? "كل شي خالص" : "All done" }

    // MARK: شاشة القفل

    /// How many are open.
    private var circular: some View {
        ZStack {
            AccessoryWidgetBackground()
            VStack(spacing: 1) {
                Image(systemName: "checklist").font(.system(size: 13, weight: .semibold))
                if entry.signedIn {
                    Text(number(entry.total))
                        .font(Theme.Typography.font(17, .bold, relativeTo: .body))
                        .minimumScaleFactor(0.6)
                        .lineLimit(1)
                }
            }
            .widgetAccentable()
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(!entry.signedIn ? signIn : ar ? "مهامي: \(number(entry.total))"
                                                          : "Tasks: \(number(entry.total))")
    }

    /// The first two by name, under the count.
    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 4) {
                Image(systemName: "checklist")
                Text(ar ? "مهامي" : "Tasks")
                Spacer(minLength: 0)
                if entry.signedIn, entry.total > 0 { Text(number(entry.total)) }
            }
            .font(Theme.Typography.font(12, .semibold, relativeTo: .caption))
            .widgetAccentable()
            if !entry.signedIn || entry.tasks.isEmpty {
                Text(entry.signedIn ? allDone : signIn).font(Theme.Typography.strong).lineLimit(2)
            } else {
                ForEach(entry.tasks.prefix(2)) { task in
                    Text(verbatim: task.text).font(Theme.Typography.label).lineLimit(1)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var inline: some View {
        Label {
            if !entry.signedIn {
                Text(signIn)
            } else if let first = entry.tasks.first {
                Text(verbatim: number(entry.total) + " · " + first.text)
            } else {
                Text(allDone)
            }
        } icon: {
            Image(systemName: "checklist")
        }
    }

    private var header: some View {
        HStack(spacing: 6) {
            SandyMark(width: 22)
            Text(ar ? "مهامي" : "Tasks").font(Theme.Typography.label).foregroundStyle(Theme.Colors.eye)
            Spacer(minLength: 0)
            if entry.total > 0 {
                Text(number(entry.total))
                    .font(Theme.Typography.label)
                    .foregroundStyle(Theme.Colors.ice)
            }
            if family != .systemSmall {
                Link(destination: SandyLinks.quickAdd) {
                    Image(systemName: "plus")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(Theme.Colors.eye)
                        .frame(width: 30, height: 30)
                        .background(Circle().fill(Theme.Colors.body))
                }
                .accessibilityLabel(ar ? "مهمة جديدة" : "New task")
            }
        }
    }
}

/// A task with its ✓, as every widget that lists them shows it.
struct WidgetTaskRow: View {
    let task: WidgetTask
    let isArabic: Bool

    var body: some View {
        HStack(spacing: 8) {
            Button(intent: CompleteTaskIntent(taskId: task.id)) {
                Image(systemName: "circle")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(Theme.Colors.ice)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(isArabic ? "خلّصت: \(task.text)" : "Complete: \(task.text)")

            Text(task.text)
                .font(Theme.Typography.quiet)
                .foregroundStyle(Theme.Colors.text)
                .lineLimit(1)
                .invalidatableContent()
            Spacer(minLength: 0)
            if task.priority == "high" {
                Circle().fill(Theme.Colors.warning).frame(width: 6, height: 6)
            }
        }
    }
}

struct SandyTasksWidget: Widget {
    static let kind = "SandyTasksWidget"

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: Self.kind, provider: SandyTasksProvider()) { entry in
            SandyTasksWidgetView(entry: entry)
        }
        .configurationDisplayName(WidgetLanguage.isArabic ? "مهام ساندي" : "Sandy's tasks")
        .description(WidgetLanguage.isArabic ? "أوّل مهامك. كمّلها من الشاشة الرئيسية، وشوفها على شاشة القفل."
                                              : "Your first tasks. Finish them from the Home Screen, see them on the Lock Screen.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge,
                            .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}
