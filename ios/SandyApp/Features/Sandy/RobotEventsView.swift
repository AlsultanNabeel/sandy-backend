import SwiftUI

/// «شو صار عالروبوت؟» — the robot's own history (`GET /api/robot/events`, kept 30 days on the
/// server): every start with why it restarted, crashes, the wake word, each call and radio
/// opening and closing with its reason, its status changes, and the Wi-Fi and server dropping
/// and coming back. Newest first; each line says what happened and why in plain words, and the
/// board's short detail (an error code, a crash summary) under it.
struct RobotEventsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var events: [RobotEvent]?
    /// Older ones in these days than the server sent.
    @State private var hasOlder = false
    @State private var failed = false
    @State private var days = 2

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    SandySegments(options: [1, 2, 7, 30].map { ($0, AppLocale.number($0)) }, picked: $days)
                    QuietNote(String(format: lang.s("robot.events.more"), lang.n("developer.lastDays", days)))
                }
                if let events {
                    if events.isEmpty {
                        EmptyStage(line: lang.s("robot.events.empty"))
                    } else {
                        ForEach(Array(Self.byDay(events, lang).enumerated()), id: \.offset) { _, group in
                            CardGroup(title: group.day, icons: false) {
                                ForEach(Array(group.events.enumerated()), id: \.offset) { _, e in row(e) }
                            }
                        }
                        if hasOlder {
                            QuietNote(String(format: lang.s("robot.events.older"), AppLocale.number(events.count)))
                        }
                    }
                } else if failed {
                    SandyNotice(lang.s("robot.events.failed"), kind: .gentleWarning)
                } else {
                    SkeletonList(rows: 4)
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.hub.events"))
        .task(id: days) { await load() }
        .pullToRefresh { await load() }
    }

    private func load() async {
        do {
            let page = try await state.api.robotEvents(days: days)
            events = page.events
            hasOlder = page.more ?? false
            failed = false
        } catch {
            failed = events == nil
        }
    }

    /// The events under the day each was, in the order they came.
    @MainActor
    static func byDay(_ events: [RobotEvent], _ lang: LanguageManager) -> [(day: String, events: [RobotEvent])] {
        events.reduce(into: []) { groups, e in
            let day = NotificationManager.parseISO(e.at).map { TimeWords.day($0, lang: lang) } ?? ""
            if groups.last?.day == day {
                groups[groups.count - 1].events.append(e)
            } else {
                groups.append((day, [e]))
            }
        }
    }

    private func row(_ e: RobotEvent) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.md) {
            if let at = NotificationManager.parseISO(e.at) {
                Text(AppLocale.dateTime(at, dateStyle: .none, timeStyle: .short))
                    .font(Theme.Typography.label)
                    .foregroundColor(Theme.Colors.ice)
                    .monospacedDigit()
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(e.title(in: lang.lang))
                    .foregroundColor(["crash", "offline"].contains(e.kind) ? Theme.Colors.warning : Theme.Colors.text)
                    .fixedSize(horizontal: false, vertical: true)
                // A status row's detail is only the part's inner name.
                if !e.detail.isEmpty, e.kind != "status" {
                    QuietNote(e.detail).environment(\.layoutDirection, .leftToRight)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.vertical, Theme.Spacing.gap)
        .accessibilityElement(children: .combine)
    }
}

/// One row of `GET /api/robot/events`.
struct RobotEvent: Decodable {
    let at: String
    let kind: String
    let why: String
    let detail: String

    enum CodingKeys: String, CodingKey {
        case at, kind, why, detail
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        at = (try? c.decode(String.self, forKey: .at)) ?? ""
        kind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        why = (try? c.decode(String.self, forKey: .why)) ?? ""
        detail = (try? c.decode(String.self, forKey: .detail)) ?? ""
    }

    /// What happened and why, in plain words: a reason the app has no words for is left out.
    func title(in lang: AppLang) -> String {
        let said = [("kind", kind), ("why", why)].compactMap { group, word -> String? in
            let key = "robot.events.\(group).\(word)"
            let text = translate(lang, key)
            return word.isEmpty || text == key ? nil : text
        }
        return said.isEmpty ? translate(lang, "robot.events.other") : said.joined(separator: " · ")
    }
}

struct RobotEventsPage: Decodable {
    let events: [RobotEvent]
    let more: Bool?
}

extension APIClient {
    func robotEvents(days: Int) async throws -> RobotEventsPage {
        try await fetch("/api/robot/events?days=\(days)")
    }
}
