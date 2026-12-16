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
    @State private var failed = false
    @State private var days = 2

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                Picker("", selection: $days) {
                    Text("1").tag(1)
                    Text("2").tag(2)
                    Text("7").tag(7)
                    Text("30").tag(30)
                }
                .pickerStyle(.segmented)
                Text(String(format: lang.s("robot.events.more"), String(days)))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
                if let events {
                    if events.isEmpty {
                        SandyNotice(lang.s("robot.events.empty"), kind: .info)
                    } else {
                        SandyCard {
                            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                                ForEach(Array(events.enumerated()), id: \.offset) { _, e in
                                    row(e)
                                }
                            }
                        }
                    }
                } else if failed {
                    SandyNotice(lang.s("robot.events.failed"), kind: .gentleWarning)
                } else {
                    SkeletonList(rows: 4)
                }
            }
            .padding(Theme.Spacing.md)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.hub.events"))
        .task(id: days) { await load() }
        .pullToRefresh { await load() }
    }

    private func load() async {
        do {
            events = try await state.api.robotEvents(days: days)
            failed = false
        } catch {
            failed = events == nil
        }
    }

    /// A word the app has no words for (a status id, a new reason) shows as the board sent it.
    private func say(_ group: String, _ word: String) -> String {
        let key = "robot.events.\(group).\(word)"
        let text = lang.s(key)
        return text == key || text.isEmpty ? word : text
    }

    private func icon(_ kind: String) -> (String, Color) {
        switch kind {
        case "crash": return ("exclamationmark.octagon.fill", Theme.Colors.warn)
        case "boot": return ("power", Theme.Colors.secondaryText)
        case "offline": return ("icloud.slash", Theme.Colors.warn)
        case "online": return ("icloud", Theme.Colors.success)
        case "wifi": return ("wifi", Theme.Colors.secondaryText)
        case "radio": return ("radio", Theme.Colors.secondaryText)
        case "call": return ("phone", Theme.Colors.secondaryText)
        case "wake": return ("ear", Theme.Colors.secondaryText)
        default: return ("circle", Theme.Colors.secondaryText)
        }
    }

    private func row(_ e: RobotEvent) -> some View {
        let (name, color) = icon(e.kind)
        let title = e.why.isEmpty ? say("kind", e.kind) : "\(say("kind", e.kind)) · \(say("why", e.why))"
        return HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            Image(systemName: name).foregroundColor(color).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.primaryText)
                    .fixedSize(horizontal: false, vertical: true)
                if let when = BlockDate.text(e.at) {
                    Text(when)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
                if !e.detail.isEmpty {
                    Text(e.detail)
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .fixedSize(horizontal: false, vertical: true)
                        .environment(\.layoutDirection, .leftToRight)
                }
            }
        }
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
}

extension APIClient {
    private struct RobotEventsResponse: Decodable {
        let events: [RobotEvent]
    }

    func robotEvents(days: Int) async throws -> [RobotEvent] {
        let r: RobotEventsResponse = try await fetch("/api/robot/events?days=\(days)")
        return r.events
    }
}
