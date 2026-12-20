import Foundation

/// The server's word on his «reply on the robot» switch (`GET/POST /api/robot-voice`).
struct RobotVoiceState: Decodable, Equatable {
    let on: Bool
    /// A robot can speak now; when not, `why` says what stops it.
    let ready: Bool
    let why: String
}

/// What a chat reply says of it (`result["robot_voice"]`): said by the robot, or why not.
struct RobotVoiceHeard: Equatable {
    let spoken: Bool
    let why: String

    static func from(_ value: Any?) -> RobotVoiceHeard? {
        guard let obj = value as? [String: Any], let spoken = obj["spoken"] as? Bool else { return nil }
        return RobotVoiceHeard(spoken: spoken, why: obj["why"] as? String ?? "")
    }

    /// The line under the reply, from `chat.robotVoice.*`.
    var lineKey: String {
        spoken ? "chat.robotVoice.said" : "chat.robotVoice.\(why.isEmpty ? "offline" : why)"
    }
}

/// His «reply on the robot» switch (ARCHITECTURE_MAP §2.4f): her chat replies spoken by the robot,
/// and the app's call heard from its speaker. One state for the chat's button and the call's. The
/// server keeps it, so a switch turned by talk («خلي الروبوت يرد») shows here with the next reply.
@MainActor
final class RobotVoice: ObservableObject {
    static let shared = RobotVoice()

    @Published private(set) var on = false
    /// While on: what stops the robot speaking now (`none`, `old`, `offline`, `on_call`,
    /// `minutes`), "" when it can.
    @Published private(set) var why = ""
    /// The open call's voice comes from the robot (its `{"type":"robot_voice"}` frame).
    @Published private(set) var onCall = false
    @Published private(set) var saving = false
    /// The last chat reply was said by the robot, so the phone does not read it aloud too.
    private(set) var spokeLast = false

    func pull(api: APIClient) async {
        guard let state = try? await api.robotVoice() else { return }
        apply(state)
    }

    func toggle(api: APIClient) async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        let want = !on
        on = want   // shown at once; the server's answer settles it
        Haptics.play(.selection)
        do {
            let state = try await api.setRobotVoice(want)
            apply(state)
        } catch {
            on = !want
            Haptics.play(.failure)
        }
    }

    func apply(_ state: RobotVoiceState) {
        on = state.on
        why = state.on && !state.ready ? state.why : ""
    }

    /// A chat reply's word on it; none means the switch was off for that reply.
    func heard(_ heard: RobotVoiceHeard?) {
        spokeLast = heard?.spoken == true
        on = heard != nil
        why = heard.map { $0.spoken ? "" : $0.why } ?? ""
    }

    /// The call's frame: `on` true, her voice is the robot's; false with a `why`, the switch is
    /// on and no robot can speak; false alone, the switch went off.
    func callFrame(_ frame: [String: Any]) {
        let speaking = frame["on"] as? Bool ?? false
        let reason = frame["why"] as? String ?? ""
        onCall = speaking
        on = speaking || !reason.isEmpty
        why = speaking ? "" : reason
    }

    func callEnded() {
        onCall = false
    }
}
