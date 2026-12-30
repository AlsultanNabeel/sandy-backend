import SwiftUI

/// «صوتي»: whether she knows the owner's voice, and teaching it to her from the robot's own
/// mic (`/api/voice/enroll`). The clips are the next robot turns; this screen only starts it
/// and follows along.
struct VoiceLearnView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var status: VoiceEnrollStatus?
    @State private var failed = false
    @State private var unread = false

    var body: some View {
        StagePage(mood: status?.collecting == nil ? "curious" : "listening", caption: lang.s("robot.hub.voice"),
                  title: title,
                  line: status.map { lang.s($0.enrolled ? "robot.voice.known" : "robot.voice.unknown") }) {
            if let s = status, let n = s.collecting {
                FillLine(share: Double(n) / Double(max(s.needed, 1))).frame(maxWidth: 260)
            } else {
                SandyButton(title: lang.s(status?.enrolled == true ? "robot.voice.again" : "robot.voice.start"),
                            weight: status?.enrolled == true ? .second : .main) { Task { await start() } }
            }
            QuietNote(lang.s("robot.voice.howto"))
            if failed { SandyNotice(lang.s("robot.voice.failed"), kind: .gentleWarning) }
            if unread && status == nil { SandyNotice(lang.s("robot.voice.unread"), kind: .gentleWarning) }
        }
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        // Followed while learning: each robot turn moves it on.
        .task {
            while !Task.isCancelled {
                await load()
                try? await Task.sleep(nanoseconds: status?.collecting == nil ? 30_000_000_000 : 3_000_000_000)
            }
        }
    }

    /// How far the learning is, or what this page does.
    private var title: String {
        guard let s = status, let n = s.collecting else { return lang.s("robot.voice.title") }
        return String(format: lang.s("robot.voice.progress"), AppLocale.number(n), AppLocale.number(s.needed))
    }

    private func load() async {
        do {
            status = try await state.api.voiceEnrollStatus()
            unread = false
        } catch {
            if !error.isCancellation { unread = true }
        }
    }

    private func start() async {
        do {
            try await state.api.startVoiceEnroll()
            failed = false
            await load()
        } catch {
            failed = true
        }
    }
}

/// What `GET /api/voice/enroll` answers.
struct VoiceEnrollStatus: Decodable {
    let enrolled: Bool
    let collecting: Int?
    let needed: Int
}

extension APIClient {
    func voiceEnrollStatus() async throws -> VoiceEnrollStatus {
        try await fetch("/api/voice/enroll")
    }

    func startVoiceEnroll() async throws {
        struct Reply: Decodable { let ok: Bool? }
        let _: Reply = try await fetch("/api/voice/enroll", method: "POST")
    }
}
