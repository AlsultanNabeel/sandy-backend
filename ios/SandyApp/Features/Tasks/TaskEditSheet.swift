import SwiftUI

/// Changing a task from the screen, as by talk: what it does, how often it checks, and how it
/// tells. «Review» asks the server for the same question Sandy asks by talk (new words bring
/// their check), and only «Save» on it changes the task.
struct TaskEditSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let task: ScheduledTask
    @ObservedObject var store: ScheduledTasksStore

    @State private var name = ""
    @State private var words = ""
    @State private var often = 60
    @State private var inHours = true
    @State private var mode = TaskDelivery.every
    @State private var hours = 1
    @State private var at = Calendar.current.date(bySettingHour: 21, minute: 0, second: 0, of: Date()) ?? Date()
    @State private var language = "ar"
    @State private var preview: TaskPreview?
    @State private var busy = false

    var body: some View {
        SandySheet(title: lang.s("tasks.editTitle"), detents: [.large]) {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            SheetSection(title: lang.s("tasks.name")) {
                TextField(lang.s("tasks.name"), text: $name).sheetField()
            }
            SheetSection(title: lang.s("tasks.instructions")) {
                TextField(lang.s("tasks.instructions"), text: $words, axis: .vertical)
                    .lineLimit(2...6)
                    .sheetField()
            }
            SheetSection(title: lang.s("tasks.often")) {
                Stepper(value: $often, in: 1...(inHours ? 168 : 59 * 60)) {
                    Text(often.formatted(.number.locale(AppLocale.current)))
                        .font(Theme.Typography.headline.monospacedDigit())
                        .contentTransition(.numericText(value: Double(often)))
                }
                .sheetField()
                Picker(lang.s("tasks.often"), selection: $inHours) {
                    Text(lang.s("tasks.oftenMinutes")).tag(false)
                    Text(lang.s("tasks.oftenHours")).tag(true)
                }
                .pickerStyle(.segmented)
            }
            SheetSection(title: lang.s("tasks.language")) {
                Picker(lang.s("tasks.language"), selection: $language) {
                    Text(lang.s("tasks.langAr")).tag("ar")
                    Text(lang.s("tasks.langEn")).tag("en")
                }
                .pickerStyle(.segmented)
            }
            SheetSection(title: lang.s("tasks.how")) {
                VStack(spacing: Theme.Spacing.xs) {
                    choice(TaskDelivery.instant, "tasks.howInstant")
                    choice(TaskDelivery.daily, "tasks.howDaily")
                    choice(TaskDelivery.every, "tasks.howEvery")
                }
                if mode == TaskDelivery.daily {
                    DatePicker(lang.s("tasks.at"), selection: $at, displayedComponents: .hourAndMinute)
                        .sheetField()
                }
                if mode == TaskDelivery.every {
                    Stepper(value: $hours, in: 1...168) {
                        LabeledContent(lang.s("tasks.hours"), value: hours.formatted(.number.locale(AppLocale.current)))
                    }
                    .sheetField()
                }
            }
            if let preview {
                confirm(preview)
                    .transition(.scale(scale: 0.95).combined(with: .opacity))
            } else {
                Button(action: review) {
                    Group {
                        if busy { LoadingDots() } else { Text(lang.s("tasks.review")) }
                    }
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .background(Capsule().fill(Theme.Colors.accent))
                    .opacity(change.isEmpty ? 0.4 : 1)
                }
                .buttonStyle(PressScale())
                .disabled(busy || change.isEmpty)
            }
        }
        .animation(Animation.spring(response: 0.35).reduced, value: preview == nil)
        .animation(Animation.spring(response: 0.35).reduced, value: mode)
        // A change after the review is a new question.
        .onChange(of: "\(name)|\(words)|\(often)|\(inHours)|\(language)|\(mode)|\(hours)|\(at)") { preview = nil }
        .onAppear(perform: fill)
    }

    /// One way of telling: a row with its check, the picked one marked.
    private func choice(_ value: String, _ key: String) -> some View {
        Button {
            Haptics.play(.selection)
            mode = value
        } label: {
            HStack {
                Text(lang.s(key))
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                if mode == value {
                    Image(systemName: "checkmark").foregroundColor(Theme.Colors.accent)
                        .transition(.scale.combined(with: .opacity))
                }
            }
            .sheetField()
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .accessibilityAddTraits(mode == value ? [.isSelected] : [])
    }

    /// Sandy's question about the change, as she asks it by talk, with «احفظ» under it.
    private func confirm(_ preview: TaskPreview) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                SandyAvatar(size: 32, mood: "curious")
                Text(String(format: lang.s("tasks.reviewAsk"), preview.summary))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            BubbleActions(title: lang.s("tasks.save"), busy: busy,
                          cancel: { self.preview = nil }, run: save)
        }
        .padding(Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(Theme.Colors.surface))
    }

    /// What differs from the task as it is: only that is sent.
    var change: TaskChange {
        TaskEditSheet.change(from: task, words: words, minutes: inHours ? often * 60 : often,
                             way: way, language: language, name: name)
    }

    private var way: TaskDelivery {
        switch mode {
        case TaskDelivery.instant: return TaskDelivery(mode: TaskDelivery.instant)
        case TaskDelivery.daily: return TaskDelivery(mode: TaskDelivery.daily, at: Self.clock(at))
        default: return TaskDelivery(mode: TaskDelivery.every, hours: hours)
        }
    }

    static func change(from task: ScheduledTask, words: String, minutes: Int, way: TaskDelivery,
                       language: String? = nil, name: String? = nil) -> TaskChange {
        var c = TaskChange()
        if let language, language != (task.lang ?? "ar") { c.lang = language }
        // An emptied name is no new name.
        let called = (name ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if !called.isEmpty, called != task.title { c.title = called }
        let said = words.trimmingCharacters(in: .whitespacesAndNewlines)
        if said != task.instructions { c.instructions = said }
        if minutes != task.everyMinutes { c.everyMinutes = minutes }
        if way != task.way { c.delivery = way }
        return c
    }

    /// «HH:MM» on the phone's clock, which is the server's for him.
    static func clock(_ date: Date) -> String {
        let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }

    private func fill() {
        name = task.title
        words = task.instructions
        language = task.lang ?? "ar"
        inHours = task.everyMinutes % 60 == 0
        often = inHours ? max(task.everyMinutes / 60, 1) : max(task.everyMinutes, 1)
        mode = task.way.mode
        hours = task.way.hours ?? 1
        if let saved = task.way.at, mode == TaskDelivery.daily {
            let hm = saved.split(separator: ":").compactMap { Int($0) }
            if hm.count == 2 {
                at = Calendar.current.date(bySettingHour: hm[0], minute: hm[1], second: 0, of: Date()) ?? at
            }
        }
    }

    private func review() {
        busy = true
        Task {
            let asked = change
            let about = await store.preview(asked, id: task.id, api: state.api)
            // He changed it meanwhile: the question is about the words before.
            if asked == change { preview = about }
            busy = false
        }
    }

    private func save() {
        var final = change
        final.check = preview?.check
        busy = true
        Task {
            if await store.save(final, id: task.id, api: state.api) {
                Haptics.play(.success)
                dismiss()
            }
            busy = false
        }
    }
}
