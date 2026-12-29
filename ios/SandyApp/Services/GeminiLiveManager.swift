import Foundation
import AVFoundation
import Network
import SwiftUI
import os

/// مكالمة جيميني لايف الحيّة عبر ويب-سوكت `/voice`: مايك ١٦ كيلو Int16، ردّها ٢٤ كيلو.
/// المايك بيضل مفتوح وهي بتحكي (مع إلغاء الصدى) حتى تقاطعها، لو السيرفر سمح بـ `duplex`.
@MainActor
final class GeminiLiveManager: NSObject, ObservableObject {
    /// One call for the whole app: it keeps going while the call screen is closed.
    static let shared = GeminiLiveManager()

    enum Phase: Equatable { case idle, connecting, listening, speaking }

    /// A call is on (from start until it is ended or drops).
    @Published private(set) var inCall = false

    /// Each transition plays a haptic and drives the call's Live Activity.
    @Published var phase: Phase = .idle {
        didSet {
            guard phase != oldValue else { return }
            switch phase {
            case .listening: Haptics.play(.listening)
            case .speaking:  Haptics.play(.speaking)
            case .idle, .connecting: break
            }
            CallLiveActivity.shared.phaseChanged(phase, listening: listeningMode)
            showAfterwards()
            if goingAfterGoodbye, phase != .speaking { closeAfterGoodbye() }
        }
    }
    /// She ended the call when he asked (`ended`): set once her goodbye has played here, and the
    /// call screen closes.
    @Published private(set) var saidGoodbye = false
    /// Her goodbye is still playing: the call closes when it is done (`goodbyeMax` at most).
    private var goingAfterGoodbye = false
    static let goodbyeMax: Duration = .seconds(8)
    /// Listening mode (the server's `mode` frame): she is silent and writes down what is said
    /// until he says he's done, says her name, or taps «done» (`endListening`).
    @Published private(set) var listeningMode = false {
        didSet {
            guard listeningMode != oldValue else { return }
            listeningSince = listeningMode ? Date() : nil
            CallLiveActivity.shared.phaseChanged(phase, listening: listeningMode)
        }
    }
    /// When listening mode began, for the call screen's timer.
    @Published private(set) var listeningSince: Date?
    /// The mic is muted by its button: she hears nothing until it is on again, or a new call.
    @Published var muted = false {
        didSet { audio.setMuted(muted) }
    }
    /// How loud her voice is right now, 0...1. The call screen asks for it each frame.
    private(set) var loudness = 0.0
    /// The mood of the reply she just gave (`end_turn`), kept on her for a moment once it has played.
    @Published private(set) var moodAfter: String?
    /// A scene of real work for her to play over her mood: the server names it.
    @Published private(set) var scene: SandyPlay?
    static let moodAfterFor: Duration = .seconds(4)
    private var next: (mood: String?, scene: String?)
    private var forgetting: Task<Void, Never>?
    /// She is running a tool; the silence before her answer is work.
    @Published var working = false {
        didSet { if !working { workingLine = "" } }
    }
    /// With the live lines on, what she does while the tool runs (the `working` frame's `line`).
    @Published var workingLine = ""
    @Published var permissionDenied = false
    @Published var errorText = ""
    /// The server no longer knows this sign-in: the app goes to the sign-in screen, as for a 401.
    var onSignedOut: (() -> Void)?
    /// The server no longer serves this version of the app: the update screen, as for a 426.
    var onUpdateRequired: (() -> Void)?
    /// The account has not agreed to the AI services: the consent screen, as for a 403.
    var onConsentNeeded: (() -> Void)?

    private var ws: URLSessionWebSocketTask?
    /// Sends a control frame on the call's socket; set when it connects (tests set their own).
    var sendText: (String) -> Void = { _ in }
    private let audio: LiveAudio
    private var stopped = false

    /// A dropped line is dialled again on the same screen, a little later each time; the server
    /// lets this phone's new call take the old one's place and carries the talk on (`resume`).
    static let redialWaits: [Duration] = [.seconds(1), .seconds(3), .seconds(6)]
    static let answerLimit: Duration = .seconds(10)
    static let pingEvery: Duration = .seconds(5)
    /// How long a changed network has to answer before the line counts as dead.
    static let pongLimit: Duration = .seconds(3)
    /// A line up this many pings is a good one: the next drop has all its tries again.
    static let goodPings = 6
    /// Opens the line; tests set their own.
    lazy var dial: (_ baseURL: String, _ token: String) -> Void = { [weak self] in
        self?.connect(baseURL: $0, token: $1)
    }
    private var address: (baseURL: String, token: String)?
    /// The server answered this call once: before that, a failure is just a call that did not start.
    private var answered = false
    private var redials = 0
    private var redialing: Task<Void, Never>?
    private var watching: Task<Void, Never>?
    private var unanswered = 0
    private var path: NWPathMonitor?
    private var interface: NWInterface.InterfaceType?

    /// `audio` is the call's sound; tests pass their own.
    init(audio: LiveAudio = LiveAudioBridge()) {
        self.audio = audio
        super.init()
        audio.onLost = { [weak self] in
            Task { @MainActor in
                guard let self, !self.stopped else { return }
                self.fail(L10nErrors.s("liveAudioCut"))
            }
        }
    }

    func start(baseURL: String, token: String) {
        errorText = ""
        // One shared manager: an earlier «no mic» must not outlive the user allowing it.
        permissionDenied = false
        begin(baseURL: baseURL, token: token)
        AVAudioApplication.requestRecordPermission { [weak self] granted in
            Task { @MainActor in
                guard let self, !self.stopped else { return }
                if !granted {
                    // No mic, no call: the bar over the tabs must not offer one to go back to.
                    self.permissionDenied = true
                    self.inCall = false
                    return
                }
                self.dial(baseURL, token)
            }
        }
    }

    /// A new call's own state (internal for tests).
    func begin(baseURL: String, token: String) {
        stopped = false
        saidGoodbye = false
        goingAfterGoodbye = false
        muted = false
        inCall = true
        address = (baseURL, token)
        answered = false
        redials = 0
    }

    func stop() {
        stopped = true
        teardown()
    }

    /// The call cannot go on (its sound did not start, or did not come back after an
    /// interruption): everything is let go, as when it drops, and the screen says why.
    private func fail(_ line: String, alarm: Bool = true) {
        stopped = true
        teardown()
        errorText = line
        if alarm { Haptics.play(.failure) }
    }

    /// Shared by user stop and a dropped connection, so a drop also releases mic and audio session.
    private func teardown() {
        // A call that ran may have added or changed reminders and lists: the screens and the
        // phone's notifications reload.
        if inCall || phase != .idle { NotificationCenter.default.post(name: .sandyBlocksChanged, object: nil) }
        hangUp()
        redialing?.cancel()
        redialing = nil
        address = nil
        phase = .idle
        inCall = false
        muted = false
        listeningMode = false
        sendText = { _ in }
        loudness = 0
        working = false
        next = (nil, nil)
        scene = nil
        RobotVoice.shared.callEnded()
        // The radio plays on (back up from its duck): the session stays, as its own playback.
        if RadioPlayer.shared.isPlaying {
            RadioPlayer.shared.keepSession()
        } else {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    /// The line and its sound let go, the call itself not yet over.
    private func hangUp() {
        watching?.cancel()
        watching = nil
        path?.cancel()
        path = nil
        interface = nil
        ws?.cancel(with: .goingAway, reason: nil)
        ws = nil
        audio.stop()
    }

    /// The line died (internal for tests): dialled again while tries are left, else the call is over.
    func dropped() {
        guard !stopped, inCall else { return }
        guard answered, let address, redials < Self.redialWaits.count else {
            stopped = true
            teardown()
            errorText = L10nErrors.s("liveConnectionLost")
            Haptics.play(.failure)
            return
        }
        let wait = Self.redialWaits[redials]
        redials += 1
        hangUp()
        working = false
        loudness = 0
        listeningMode = false
        phase = .connecting
        redialing?.cancel()
        redialing = Task { [weak self] in
            try? await Task.sleep(for: wait)
            guard !Task.isCancelled, let self, !self.stopped else { return }
            self.dial(address.baseURL, address.token)
        }
    }

    /// Nothing tells a phone its line is dead (it left the Wi-Fi): the server must answer the
    /// call in time and then every ping, and at once when the network changes.
    private func watch(_ task: URLSessionWebSocketTask) {
        unanswered = 0
        watching?.cancel()
        watching = Task { [weak self, weak task] in
            try? await Task.sleep(for: Self.answerLimit)
            var pings = 0
            while !Task.isCancelled, let self, let task, task === self.ws {
                if self.phase == .connecting || self.unanswered >= 2 { self.dropped(); return }
                self.ping(task)
                pings += 1
                if pings == Self.goodPings { self.redials = 0 }
                try? await Task.sleep(for: Self.pingEvery)
            }
        }
        let monitor = NWPathMonitor()
        monitor.pathUpdateHandler = { [weak self, weak task] now in
            let kind = now.availableInterfaces.first?.type
            Task { @MainActor in
                guard let self, let task, task === self.ws, now.status == .satisfied else { return }
                let before = self.interface
                self.interface = kind
                guard let before, before != kind, self.phase != .connecting else { return }
                self.ping(task)
                let asked = self.unanswered
                try? await Task.sleep(for: Self.pongLimit)
                if task === self.ws, self.unanswered >= asked { self.dropped() }
            }
        }
        monitor.start(queue: DispatchQueue(label: "sandy.call.path"))
        path = monitor
    }

    private func ping(_ task: URLSessionWebSocketTask) {
        unanswered += 1
        task.sendPing { [weak self, weak task] error in
            guard error == nil else { return }
            Task { @MainActor in
                if let self, let task, task === self.ws { self.unanswered = 0 }
            }
        }
    }

    private func connect(baseURL: String, token: String) {
        guard let url = Self.wsURL(from: baseURL) else {
            fail(L10nErrors.s("badAddress")); return
        }
        phase = .connecting
        // The app's one session, so its settings reach the call too.
        let task = APIClient.session.webSocketTask(with: url)
        ws = task
        task.resume()
        sendText = { [weak task] text in task?.send(.string(text)) { _ in } }

        // تحية المالك (JWT) — يقابل HMAC تبع الجهاز.
        // `app` says which app this is, so the server can tell an old one to update.
        let greeting: [String: Any] = ["type": "hello", "token": token, "app": AppInfo.wire]
        if let data = try? JSONSerialization.data(withJSONObject: greeting),
           let hello = String(data: data, encoding: .utf8) {
            task.send(.string(hello)) { _ in }
        }

        audio.send = { [weak task] frame in
            task?.send(.data(frame)) { _ in }
        }
        audio.onLoudness = { [weak self] loudness in
            Task { @MainActor in self?.loudness = loudness }
        }
        audio.onSpeaking = { [weak self] speaking in
            Task { @MainActor in
                guard let self, self.phase != .idle, self.phase != .connecting else { return }
                if speaking { self.working = false }
                self.phase = speaking ? .speaking : .listening
            }
        }
        receiveLoop()
        watch(task)
    }

    private func receiveLoop() {
        guard let task = ws else { return }
        // Runs off the main actor: use the thread-safe audio bridge here, hop back to re-arm.
        let audio = self.audio
        task.receive { [weak self, weak task] result in
            guard let self else { return }
            switch result {
            case .failure:
                Task { @MainActor in
                    // A late failure from a previous socket must not end the call that replaced it.
                    guard !self.stopped, let task, task === self.ws else { return }
                    self.dropped()
                }
            case .success(let message):
                switch message {
                case .string(let text):
                    Task { @MainActor in
                        guard let task, task === self.ws else { return }
                        self.handleText(text)
                    }
                case .data(let data):   audio.enqueuePlayback(data)
                @unknown default: break
                }
                Task { @MainActor in
                    guard let task, task === self.ws else { return }
                    self.receiveLoop()
                }
            }
        }
    }

    /// A text frame from the server (internal for tests).
    func handleText(_ text: String) {
        // He hung up with this one on its way: it must not open the mic again.
        guard !stopped, let d = text.data(using: .utf8),
              let m = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let type = m["type"] as? String else { return }
        switch type {
        case "auth_ok":
            answer(duplex: (m["duplex"] as? Bool) ?? false)
        case "end_turn":
            audio.markEndTurn()
            working = false
            next = (m["mood"] as? String, m["scene"] as? String)
            showAfterwards()
        case "interrupted":
            // قاطعتها: لازم تسكت هلّق، مش بعد ما يخلص اللي بالطابور.
            audio.flushPlayback()
            working = false
            next = (nil, nil)
        case "working":
            works(m)
        case "mode":
            listeningMode = (m["mode"] as? String) == "listen"
        case "robot_voice":
            // His «reply on the robot» switch: her voice on this call comes from the robot.
            RobotVoice.shared.callFrame(m)
        case "radio":
            // Her radio tool on this call: the phone's player does it.
            if let cmd = RadioCommand.from(m) { RadioPlayer.shared.apply(cmd) }
        case "listen_cue":
            // Ten quiet minutes: a soft tap and tone, then the server keeps the note and hangs up.
            Haptics.play(.cue)
            AudioServicesPlaySystemSound(Self.cueSound)
        case "error", "ended":
            serverEnded(m)
        default:
            break
        }
    }

    /// A tool runs. The frame is said again every few seconds while it does: its scene is one.
    private func works(_ m: [String: Any]) {
        if !working { play(m["scene"] as? String, seconds: 60) }
        working = true
        workingLine = (m["line"] as? String) ?? ""
    }

    /// Once her reply has played: the scene of what it did, or else its mood. Anything new she does
    /// takes its place.
    private func showAfterwards() {
        forgetting?.cancel()
        moodAfter = nil
        guard phase == .listening else { return }
        let shown = next
        next = (nil, nil)
        if shown.scene != nil { return play(shown.scene) }
        guard let mood = shown.mood else { return }
        moodAfter = mood
        forgetting = Task { [weak self] in
            try? await Task.sleep(for: Self.moodAfterFor)
            guard !Task.isCancelled else { return }
            self?.moodAfter = nil
        }
    }

    private func play(_ name: String?, seconds: Double = 0) {
        guard let name else { return }
        scene = SandyPlay(name: name, id: (scene?.id ?? 0) + 1, seconds: seconds)
    }

    /// The server let the call in. المايك مفتوح وهي بتحكي بس لمّا السيرفر يقول، حتى التراجع يصير من السيرفر.
    private func answer(duplex: Bool) {
        do {
            try audio.start(duplex: duplex)
            answered = true
            phase = .listening
        } catch {
            // Not a call left open with no sound: the socket and the call bar go too.
            fail(L10nErrors.s("liveAudioFailed"))
        }
    }

    /// He asked her to hang up and she said goodbye: nothing is dialled again (the server closes
    /// the line next), and the call ends once what she says has played here.
    private func endedByHer() {
        stopped = true
        goingAfterGoodbye = true
        if phase != .speaking { closeAfterGoodbye(); return }
        Task { [weak self] in
            try? await Task.sleep(for: Self.goodbyeMax)
            self?.closeAfterGoodbye()
        }
    }

    private func closeAfterGoodbye() {
        guard goingAfterGoodbye else { return }
        goingAfterGoodbye = false
        teardown()
        saidGoodbye = true
    }

    /// The server closes after it: «ended» when he asked her to hang up and she said goodbye; an
    /// error's own reason stays, not «the connection dropped».
    private func serverEnded(_ m: [String: Any]) {
        if m["type"] as? String == "ended" { endedByHer(); return }
        let code = m["msg"] as? String
        fail(Self.errorLine(code, why: m["why"] as? String), alarm: !Self.ordinaryEnds.contains(code ?? ""))
        if code == "auth_fail" { onSignedOut?() }
        if code == APIClient.updateCode { onUpdateRequired?() }
        if code == APIClient.consentCode { onConsentNeeded?() }
    }

    /// The system's soft «tink».
    static let cueSound: SystemSoundID = 1057

    /// He is done: the server stops writing and she asks what to keep. Only while listening.
    func endListening() {
        guard listeningMode else { return }
        sendText(#"{"type":"listen_end","by":"button"}"#)
    }

    /// Ends that are not a fault: no failure buzz.
    private static let ordinaryEnds: Set<String> = [
        "call_idle", "call_time_limit", "call_replaced", "listen_idle", APIClient.updateCode,
        APIClient.consentCode,
    ]

    /// What the call screen says for an error frame: the server's own endings of a call read
    /// as a sentence; one this app does not know is a plain line, never its code.
    static func errorLine(_ code: String?, why: String? = nil) -> String {
        if why == "restart" { return LanguageManager.shared.s("sandy.callRestart") }
        if code == "auth_fail" { return L10nErrors.s("sessionEnded") }
        if code == APIClient.updateCode { return L10nUpdate.s("line") }
        if code == APIClient.consentCode { return L10nErrors.s("consentNeeded") }
        let lines = ["call_idle": "sandy.callIdle", "call_time_limit": "sandy.callTimeLimit",
                     "call_minutes_exceeded": "sandy.callMinutesExceeded",
                     "live_quota": "sandy.callUnavailable", "live_timeout": "sandy.callUnavailable",
                     "live_model_unavailable": "sandy.callUnavailable", "live_error": "sandy.callUnavailable",
                     "server_error": "sandy.callUnavailable", "call_busy": "sandy.callBusy",
                     "call_replaced": "sandy.callReplaced", "server_busy": "sandy.serverBusy",
                     "listen_idle": "sandy.listenIdleSaved"]
        return LanguageManager.shared.s(code.flatMap { lines[$0] } ?? "sandy.callUnavailable")
    }

    static func wsURL(from baseURL: String) -> URL? {
        var s = baseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("https") {
            s = "wss" + s.dropFirst(5)
        } else if s.hasPrefix("http") {
            s = "ws" + s.dropFirst(4)
        }
        while s.hasSuffix("/") { s.removeLast() }
        return URL(string: s + "/voice")
    }
}
