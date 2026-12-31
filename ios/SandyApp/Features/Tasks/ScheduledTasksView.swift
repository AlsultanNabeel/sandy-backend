import SwiftUI

/// The tasks Sandy runs on her own: each with its state and what is new, and the email
/// their results go to. Made and changed by talk; here they are seen, paused, resumed and
/// removed.
struct ScheduledTasksView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = ScheduledTasksStore()

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if store.tasks.isEmpty && !store.loading {
                EmptyStage(line: lang.s("tasks.empty"))
            }
            CardRows(store.tasks) { task in
                SandyListLink {
                    ScheduledTaskView(taskId: task.id, store: store)
                } label: {
                    row(task)
                }
            }
            if let mail = store.email {
                EmailSection(mail: mail, store: store)
            }
        }
        .overlay { if store.loading && store.tasks.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("tasks.title"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .modifier(TasksFollow(store: store))
    }

    private func row(_ task: ScheduledTask) -> some View {
        SandyRow(icon: "clock", title: task.title, detail: TaskFormat.state(task, lang),
                 value: task.unseen > 0 ? String(format: lang.s("tasks.unseen"), number(task.unseen)) : nil,
                 dimmed: task.paused)
            .accessibilityElement(children: .combine)
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}

/// Where results are emailed: the address, whether it is confirmed, the link and stopping.
private struct EmailSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let mail: NotifyEmail
    @ObservedObject var store: ScheduledTasksStore
    @State private var address = ""
    @State private var sending = false

    var body: some View {
        SandySection(lang.s("tasks.email")) {
            if !mail.ready {
                QuietNote(lang.s("tasks.notReady"))
            } else if !mail.address.isEmpty {
                SandyCard {
                    SandyRow(icon: "envelope", title: mail.address,
                             detail: lang.s(mail.confirmed ? "tasks.confirmed" : "tasks.waiting"))
                }
                if !mail.confirmed {
                    Button(lang.s("tasks.sendLink")) { ask(mail.address) }
                        .buttonStyle(.sandySecond)
                        .disabled(sending)
                }
                Button(lang.s("tasks.stopEmail")) { Task { await store.forgetEmail(api: state.api) } }
                    .buttonStyle(.sandyLink)
            } else {
                TextField(lang.s("tasks.emailPlaceholder"), text: $address)
                    .keyboardType(.emailAddress)
                    .textContentType(.emailAddress)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .sandyField()
                Button(lang.s("tasks.sendLink")) { ask(address) }
                    .buttonStyle(.sandySecond)
                    .disabled(sending || address.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            QuietNote(lang.s("tasks.emailNote"))
        }
    }

    private func ask(_ value: String) {
        sending = true
        Task {
            if await store.askEmail(value, api: state.api) { address = "" }
            sending = false
        }
    }
}

/// One task: what it does, its state, pause or resume, remove, and what it found.
struct ScheduledTaskView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let taskId: String
    @ObservedObject var store: ScheduledTasksStore
    @State private var editing = false

    private var task: ScheduledTask? { store.tasks.first { $0.id == taskId } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                }
                if let task {
                    about(task)
                    actions(task)
                }
                PageGroup(title: lang.s("tasks.results")) {
                    if store.results.isEmpty && !store.loading { QuietNote(lang.s("tasks.noResults")) }
                    ForEach(store.results) { result in
                        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                            if let date = result.date { QuietNote(TimeWords.text(date)) }
                            Text(result.body)
                                .foregroundColor(Theme.Colors.text)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(Theme.Spacing.md)
                        .cardSurface()
                    }
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .sheet(isPresented: $editing) {
            if let task { TaskEditSheet(task: task, store: store) }
        }
        .navigationTitle(task?.title ?? lang.s("tasks.title"))
        .task {
            store.results = []
            await store.open(taskId, api: state.api)
        }
        .pullToRefresh { await store.open(taskId, api: state.api) }
    }

    /// What it does in his words, where it stands and how it tells him.
    private func about(_ task: ScheduledTask) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(task.instructions)
                .foregroundColor(Theme.Colors.text)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            SandyCard {
                SandyRow(icon: "clock", title: TaskFormat.state(task, lang),
                         detail: task.failures > 0 ? task.lastError : nil, warns: true)
                SandyRow(icon: "bell", title: TaskFormat.how(task.way, lang))
                    .accessibilityLabel(lang.s("tasks.how") + " " + TaskFormat.how(task.way, lang))
            }
        }
    }

    private func actions(_ task: ScheduledTask) -> some View {
        VStack(spacing: Theme.Spacing.xs) {
            HStack(spacing: Theme.Spacing.sm) {
                SandyButton(title: lang.s("tasks.edit"), weight: .second) { editing = true }
                SandyButton(title: lang.s(task.paused ? "tasks.resume" : "tasks.pause"), weight: .second) {
                    Haptics.play(.selection)
                    Task { await store.setPaused(!task.paused, id: task.id, api: state.api) }
                }
            }
            // At once, with «تراجع» on the bar (`ScheduledTasksStore.remove`).
            Button(lang.s("tasks.remove")) {
                store.remove(task, api: state.api)
                dismiss()
            }
            .buttonStyle(.sandyLink)
        }
    }
}

/// A change made anywhere else shows here at once: after a chat turn or a call (theirs end
/// in `sandyBlocksChanged`), on the server's `{"sync": "tasks"}` push, back in the front, and
/// every `TasksFollow.every` while the screen is open (pushes may not be set up, or held).
struct TasksFollow: ViewModifier {
    static let every: Duration = .seconds(20)
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: ScheduledTasksStore

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyTasksChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onChange(of: phase) { _, now in
                if now == .active { Task { await store.refresh(api: state.api) } }
            }
            .task {
                while !Task.isCancelled {
                    try? await Task.sleep(for: Self.every)
                    if Task.isCancelled { break }
                    if phase == .active { await store.refresh(api: state.api) }
                }
            }
    }
}

enum TaskFormat {
    /// «شغّالة · كل ساعة · الجاية: ١٠:٠٠»; one of several hours a day names them too.
    @MainActor
    static func state(_ task: ScheduledTask, _ lang: LanguageManager) -> String {
        var parts = [lang.s(task.paused ? "tasks.paused" : "tasks.running"), every(task.everyMinutes, lang)]
        if let hours = task.hours, hours.count > 1 {
            parts.append(hours.map { clock($0) }.joined(separator: lang.s("common.listSeparator")))
        }
        if !task.paused, let next = task.nextDate {
            parts.append(String(format: lang.s("tasks.next"),
                                Calendar.current.isDateInToday(next)
                                    ? next.formatted(.dateTime.hour().minute().locale(AppLocale.current))
                                    : next.formatted(.dateTime.weekday().hour().minute().locale(AppLocale.current))))
        }
        if task.failures > 0 {
            parts.append(lang.n("tasks.failures", task.failures))
        }
        return parts.joined(separator: " · ")
    }

    /// «17:00» as his phone writes the time; as it came when it is not one.
    static func clock(_ hour: String) -> String {
        let hm = hour.split(separator: ":").compactMap { Int($0) }
        guard hm.count == 2, let at = Calendar.current.date(bySettingHour: hm[0], minute: hm[1], second: 0, of: Date())
        else { return hour }
        return at.formatted(.dateTime.hour().minute().locale(AppLocale.current))
    }

    /// «فوراً كل ما يتغيّر», «ملخص مرة باليوم الساعة ٢١:٠٠», «بالكتير مرة كل ٣ ساعة».
    @MainActor
    static func how(_ way: TaskDelivery, _ lang: LanguageManager) -> String { how(way, in: lang.lang) }

    static func how(_ way: TaskDelivery, in lang: AppLang) -> String {
        switch way.mode {
        case TaskDelivery.instant: return translate(lang, "tasks.howInstant")
        case TaskDelivery.daily: return String(format: translate(lang, "tasks.howDailyAt"), way.at ?? "")
        default:
            let n = way.hours ?? 1
            return n == 1 ? translate(lang, "tasks.howHourly")
                : String(format: translate(lang, "tasks.howEverySpan"), span(n, "hour", in: lang))
        }
    }

    @MainActor
    static func every(_ minutes: Int, _ lang: LanguageManager) -> String { every(minutes, in: lang.lang) }

    /// «كل دقيقة», «كل ساعتين», «كل ٣ ساعات», «كل يوم»; «every minute», «every two hours», as
    /// Sandy says it in the chat.
    static func every(_ minutes: Int, in lang: AppLang) -> String {
        let m = max(minutes, 1)
        let (n, unit) = m % 1440 == 0 ? (m / 1440, "day") : m % 60 == 0 ? (m / 60, "hour") : (m, "minute")
        return String(format: translate(lang, "tasks.every"), span(n, unit, in: lang))
    }

    /// One, two, three to ten, eleven on, as each language counts them; English spells two to ten.
    static func span(_ n: Int, _ unit: String, in lang: AppLang) -> String {
        let size = n == 1 ? "One" : n == 2 ? "Two" : n <= 10 ? "Few" : "Many"
        let key = "tasks.\(unit)\(size)"
        guard size == "Few" || size == "Many" else { return translate(lang, key) }
        let number: String
        if lang == .en && n <= 10 {
            let words = NumberFormatter()
            words.locale = Locale(identifier: "en")
            words.numberStyle = .spellOut
            number = words.string(from: NSNumber(value: n)) ?? "\(n)"
        } else {
            number = n.formatted(.number.locale(AppLocale.locale(for: lang)))
        }
        return String(format: translate(lang, key), number)
    }
}
