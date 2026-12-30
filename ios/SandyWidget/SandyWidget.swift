// التذكيرات الجاية + عدد المهام النشطة من لقطة التطبيق بمجموعة التطبيقات (بلا شبكة ولا توكن).

import WidgetKit
import SwiftUI

private let appGroup = "group.com.sandy.app"

struct SandyEntry: TimelineEntry {
    let date: Date
    let reminderText: String?
    let reminderAt: Date?
    let activeTasks: Int
    /// افتراضيًا عربي.
    var isArabic: Bool = true
    /// The large size: the reminders after the next one, and his first tasks.
    var later: [UpcomingReminders.Ring] = []
    var tasks: [WidgetTask] = []
}

struct SandyProvider: TimelineProvider {
    private var store: UserDefaults? { UserDefaults(suiteName: appGroup) }

    func placeholder(in context: Context) -> SandyEntry {
        SandyEntry(date: Date(), reminderText: said(WidgetLanguage.isArabic, "تذكيرك الجاي", "Your next reminder"),
                   reminderAt: Date().addingTimeInterval(3600), activeTasks: 3)
    }

    func getSnapshot(in context: Context, completion: @escaping (SandyEntry) -> Void) {
        completion(currentEntry())
    }

    /// One entry per reminder's time: each shows until it rings, then the next. The app
    /// reloads the timeline whenever its reminders change.
    func getTimeline(in context: Context, completion: @escaping (Timeline<SandyEntry>) -> Void) {
        let up = upcoming
        let entries = up.timeline(from: Date()).map { entry(at: $0.date, ring: $0.ring, of: up) }
        completion(Timeline(entries: entries, policy: .atEnd))
    }

    private func currentEntry() -> SandyEntry {
        let now = Date()
        let up = upcoming
        return entry(at: now, ring: up.timeline(from: now).first?.ring, of: up)
    }

    private var upcoming: UpcomingReminders {
        guard let data = store?.data(forKey: UpcomingReminders.key),
              let up = try? JSONDecoder().decode(UpcomingReminders.self, from: data) else {
            return UpcomingReminders(rings: [])
        }
        return up
    }

    private func entry(at date: Date, ring: UpcomingReminders.Ring?, of up: UpcomingReminders) -> SandyEntry {
        let ahead = up.rings.filter { $0.at > date }.sorted { $0.at < $1.at }
        return SandyEntry(
            date: date,
            reminderText: ring?.text,
            reminderAt: ring?.at,
            activeTasks: store?.integer(forKey: "active_tasks") ?? 0,
            isArabic: WidgetLanguage.isArabic,
            later: Array(ahead.dropFirst().prefix(2)),
            tasks: Array(WidgetTaskCache.load().prefix(4)))
    }
}

struct SandyWidgetEntryView: View {
    var entry: SandyEntry
    @Environment(\.widgetFamily) private var family

    /// ar → أرقام وأسماء عربية، en → إنجليزي.
    private var locale: Locale { Locale(identifier: entry.isArabic ? "ar" : "en") }

    private static let countFormatter = NumberFormatter()

    private var countText: String {
        let f = Self.countFormatter
        f.locale = locale
        return f.string(from: NSNumber(value: entry.activeTasks)) ?? String(entry.activeTasks)
    }

    private var isAccessory: Bool {
        family == .accessoryCircular || family == .accessoryRectangular || family == .accessoryInline
    }

    var body: some View {
        content
            .environment(\.locale, locale)
            .environment(\.layoutDirection, entry.isArabic ? .rightToLeft : .leftToRight)
            // A tap outside the buttons opens what is shown: his reminders, or the chat with none.
            .widgetURL(entry.reminderText == nil ? SandyLinks.chat : SandyLinks.reminders)
            .containerBackground(for: .widget) {
                isAccessory ? Color.clear : Theme.Colors.home
            }
    }

    @ViewBuilder
    private var content: some View {
        switch family {
        case .accessoryCircular:    circular
        case .accessoryRectangular: rectangular
        case .accessoryInline:      inline
        case .systemMedium:
            HStack(spacing: 12) {
                summary
                actions
            }
        case .systemLarge:          large
        default:
            summary
        }
    }

    // MARK: الشاشة الرئيسية

    private var name: some View {
        HStack(spacing: 6) {
            SandyMark(width: 22)
            Text(said(entry.isArabic, "ساندي", "Sandy")).font(Theme.Typography.label).foregroundStyle(Theme.Colors.eye)
            Spacer(minLength: 0)
        }
    }

    private var activeLine: some View {
        Text(said(entry.isArabic, "%@ مهام نشطة", "%@ active tasks", countText))
            .font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
    }

    /// The next three reminders, his first tasks with their ✓, and the three buttons.
    private var large: some View {
        VStack(alignment: .leading, spacing: 8) {
            name
            if let reminder = entry.reminderText, let at = entry.reminderAt {
                ringRow(reminder, at, next: true)
                ForEach(Array(entry.later.enumerated()), id: \.offset) { _, ring in
                    ringRow(ring.text, ring.at, next: false)
                }
            } else {
                Text(said(entry.isArabic, "ما في تذكيرات قادمة", "No upcoming reminders"))
                    .font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
            }
            Rectangle().fill(Theme.Colors.line).frame(height: 1)
            activeLine
            ForEach(entry.tasks) { task in WidgetTaskRow(task: task, isArabic: entry.isArabic) }
            Spacer(minLength: 0)
            HStack(spacing: 6) { buttons }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func ringRow(_ text: String, _ at: Date, next: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(verbatim: text)
                .font(next ? Theme.Typography.strong : Theme.Typography.quiet)
                .foregroundStyle(next ? Theme.Colors.eye : Theme.Colors.text)
                .lineLimit(1)
            Spacer(minLength: 0)
            // Another day's says which: its hour alone reads as today's.
            Group {
                if Calendar.current.isDate(at, inSameDayAs: entry.date) {
                    Text(at, style: .time)
                } else {
                    Text(at.formatted(.dateTime.weekday(.abbreviated).hour().minute().locale(locale)))
                }
            }
            .font(Theme.Typography.quiet)
            .foregroundStyle(next ? Theme.Colors.ice : Theme.Colors.quiet)
        }
    }

    private var summary: some View {
        VStack(alignment: .leading, spacing: 6) {
            name
            if let reminder = entry.reminderText {
                Text(reminder).font(Theme.Typography.strong).foregroundStyle(Theme.Colors.eye).lineLimit(2)
                if let at = entry.reminderAt {
                    Text(at, style: .time).font(Theme.Typography.label).foregroundStyle(Theme.Colors.ice)
                }
            } else {
                Text(said(entry.isArabic, "ما في تذكيرات قادمة", "No upcoming reminders"))
                    .font(Theme.Typography.quiet).foregroundStyle(Theme.Colors.quiet)
            }
            Spacer(minLength: 0)
            activeLine
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// مكالمة صوتية، شات، إضافة سريعة.
    private var actions: some View {
        VStack(spacing: 6) { buttons }
            .frame(width: 104)
    }

    @ViewBuilder
    private var buttons: some View {
        actionButton(SandyLinks.call, icon: "waveform",
                     title: said(entry.isArabic, "احكي", "Talk"), prominent: true)
        actionButton(SandyLinks.chat, icon: "text.bubble",
                     title: said(entry.isArabic, "شات", "Chat"), prominent: false)
        actionButton(SandyLinks.quickAdd, icon: "plus",
                     title: said(entry.isArabic, "إضافة", "Add"), prominent: false)
    }

    private func actionButton(_ url: URL, icon: String, title: String, prominent: Bool) -> some View {
        Link(destination: url) {
            HStack(spacing: 6) {
                Image(systemName: icon).font(.system(size: 13, weight: .semibold))
                Text(title).font(Theme.Typography.label)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .foregroundStyle(prominent ? Theme.Colors.eye : Theme.Colors.ice)
            .padding(.horizontal, 10)
            .frame(maxWidth: .infinity, minHeight: 34)
            .background(Capsule().fill(prominent ? Theme.Colors.body : Theme.Colors.surface2))
        }
    }

    // MARK: شاشة القفل

    private var circular: some View {
        ZStack {
            AccessoryWidgetBackground()
            circularGlyph
        }
    }

    private var circularGlyph: some View {
        VStack(spacing: 1) {
            SandyMark(width: 28)
            if let at = entry.reminderAt {
                Text(at, style: .time)
                    .font(Theme.Typography.font(10, .semibold, relativeTo: .caption2))
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
            }
        }
        .widgetAccentable()
        .accessibilityLabel(said(entry.isArabic, "ساندي", "Sandy"))
    }

    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 4) {
                SandyMark(width: 18)
                Text(said(entry.isArabic, "ساندي", "Sandy"))
                if let at = entry.reminderAt {
                    Spacer(minLength: 0)
                    Text(at, style: .time)
                }
            }
            .font(Theme.Typography.font(12, .semibold, relativeTo: .caption))
            .widgetAccentable()
            Text(entry.reminderText
                 ?? (said(entry.isArabic, "ما في تذكيرات قادمة", "No upcoming reminders")))
                .font(Theme.Typography.strong)
                .lineLimit(2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var inline: some View {
        if let reminder = entry.reminderText, let at = entry.reminderAt {
            Text(at, style: .time) + Text(" · " + reminder)
        } else if let reminder = entry.reminderText {
            Text(reminder)
        } else {
            Text(said(entry.isArabic, "ساندي · ما في تذكيرات", "Sandy · No reminders"))
        }
    }
}

struct SandyWidget: Widget {
    let kind = "SandyWidget"

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: SandyProvider()) { entry in
            SandyWidgetEntryView(entry: entry)
        }
        .configurationDisplayName(said(WidgetLanguage.isArabic, "ساندي", "Sandy"))
        .description(said(WidgetLanguage.isArabic, "تذكيرك الجاي ومهامك.", "Your next reminder and your tasks."))
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge,
                            .accessoryCircular, .accessoryRectangular, .accessoryInline])
    }
}
