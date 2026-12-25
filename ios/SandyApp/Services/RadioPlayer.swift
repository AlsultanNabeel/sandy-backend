import AVFoundation
import Combine
import MediaPlayer
import UIKit

/// What actually makes the sound: `AVPlayer` in the app, a stand-in in tests.
@MainActor
protocol RadioEngine: AnyObject {
    var volume: Float { get set }
    /// The link failed, or stalled longer than `RadioPlayer.stallLimit`.
    var onDead: (() -> Void)? { get set }
    func play(_ url: URL)
    func stop()
}

/// The radio on the phone (phase six, ARCHITECTURE_MAP §2.4f): one station at a time, from a chat
/// reply, a call's frame or the bar. A dead link moves to the station's next backup by itself; with
/// none left the server is told and hands back the next station. It plays at its gain, ducked to
/// `duckLevel` while Sandy talks (a call, a reply read aloud), stops at its sleep timer after a
/// fade, and on its own after `quietLimit` with no word from him. It asks the server what plays
/// every `pollEvery` while on, and when the app comes back, so the robot starting takes it off.
@MainActor
final class RadioPlayer: ObservableObject {
    static let shared = RadioPlayer()

    static let duckLevel: Float = 0.15
    static let stallLimit: TimeInterval = 8
    static let quietLimit: TimeInterval = 4 * 3600
    static let pollEvery: TimeInterval = 30
    static let sleepFade: TimeInterval = 5

    @Published private(set) var station: RadioStation?
    @Published private(set) var stopAt: Date?
    var isPlaying: Bool { station != nil }

    weak var server: RadioServer?
    private let engine: RadioEngine
    private let now: () -> Date
    /// The once-a-second `tick` runs by itself (a test calls it with its own clock).
    private let ticks: Bool
    private var links: [URL] = []
    private var linkAt = 0
    private var gain = 50
    private var ducks: Set<String> = []
    private var fading = false
    /// A phone call or Siri has the sound now.
    private var silenced = false
    private var lastTalk = Date.distantPast
    private var lastPoll = Date.distantPast
    private var rev = -1
    private var ticker: Timer?
    private var bag: Set<AnyCancellable> = []

    init(engine: RadioEngine? = nil, now: @escaping () -> Date = Date.init, ticks: Bool = true) {
        self.engine = engine ?? AVRadioEngine()
        self.now = now
        self.ticks = ticks
        self.engine.onDead = { [weak self] in self?.linkDied() }
    }

    /// Wired once the app is up: Sandy's calls duck it, the app coming back asks what plays, and
    /// the lock screen's buttons stop it.
    func attach(server: RadioServer) {
        self.server = server
        guard bag.isEmpty else { return }
        GeminiLiveManager.shared.$inCall
            .removeDuplicates()
            .sink { [weak self] inCall in
                self?.duck("call", inCall)
                if inCall { self?.heard() }
            }
            .store(in: &bag)
        NotificationCenter.default.publisher(for: UIApplication.willEnterForegroundNotification)
            .sink { [weak self] _ in
                // The end of an interruption is not always told; he is back, so it is over.
                self?.interrupted(false)
                Task { await self?.poll() }
            }
            .store(in: &bag)
        NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] note in
                guard let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                      let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
                let options = AVAudioSession.InterruptionOptions(
                    rawValue: note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
                self?.interrupted(type == .began, resume: options.contains(.shouldResume))
            }
            .store(in: &bag)
        NotificationCenter.default.publisher(for: AVAudioSession.routeChangeNotification)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] note in
                // Headphones out: the system paused it, and it must not blare from the speaker.
                let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt ?? 0
                if AVAudioSession.RouteChangeReason(rawValue: raw) == .oldDeviceUnavailable { self?.stop() }
            }
            .store(in: &bag)
        let center = MPRemoteCommandCenter.shared()
        for command in [center.pauseCommand, center.stopCommand] {
            command.addTarget { [weak self] _ in
                MainActor.assumeIsolated { self?.stop() }   // the center calls on the main thread
                return .success
            }
        }
    }

    // MARK: - What the server says

    /// A command from a reply, a frame, the bar or a poll. One older than the last is ignored.
    func apply(_ cmd: RadioCommand) {
        guard cmd.rev >= rev else { return }
        rev = cmd.rev
        gain = min(max(cmd.gain, 0), 100)
        if cmd.place != "phone" {
            stop()   // the robot plays it: one station per account
            return
        }
        switch cmd.action {
        case "stop":
            stop()
        case "play", "next":
            if let next = cmd.station, next != station { start(next) }
            stopAt = cmd.stopAt
        default:   // gain, sleep: the station stays
            stopAt = cmd.stopAt
        }
        heard()
        setVolume()
    }

    /// He said something (a reply, a call): the quiet limit starts again.
    func heard() {
        lastTalk = now()
    }

    /// Sandy talks over it (`reason`: "call", "speech"): down to `duckLevel`, back after.
    func duck(_ reason: String, _ on: Bool) {
        if on { ducks.insert(reason) } else { ducks.remove(reason) }
        setVolume()
    }

    /// A phone call or Siri took the sound: it plays again after, or, when the system says not
    /// to, it is off and says so.
    func interrupted(_ began: Bool, resume: Bool = true) {
        guard began != silenced else { return }
        silenced = began
        guard !began, station != nil, links.indices.contains(linkAt) else { return }
        guard resume else { stop(); return }
        activateSession()
        engine.play(links[linkAt])
        setVolume()
    }

    func stop() {
        guard station != nil || !links.isEmpty else { return }
        engine.stop()
        station = nil
        stopAt = nil
        links = []
        fading = false
        ticker?.invalidate()
        ticker = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    /// Signed out: nothing of this account plays on, and the next one's revisions start fresh.
    func reset() {
        stop()
        rev = -1
        ducks = []
    }

    /// The level the engine is set to now: its gain, ducked while she talks.
    var level: Float {
        let base = Float(gain) / 100
        return ducks.isEmpty ? base : base * Self.duckLevel
    }

    // MARK: - Playing

    private func start(_ next: RadioStation) {
        let urls = next.links
        guard !urls.isEmpty else { return }
        station = next
        links = urls
        linkAt = 0
        fading = false
        activateSession()
        engine.play(urls[0])
        setVolume()
        MPNowPlayingInfoCenter.default().nowPlayingInfo = [
            MPMediaItemPropertyTitle: next.name,
            MPNowPlayingInfoPropertyIsLiveStream: true,
        ]
        if ticks && ticker == nil {
            ticker = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
                Task { @MainActor in self?.tick() }
            }
        }
    }

    /// The link went: its next backup, else the server is told and gives the next station.
    func linkDied() {
        guard let current = station else { return }
        NoticeCenter.shared.post(L10nRadio.s("switched"))
        if linkAt + 1 < links.count {
            linkAt += 1
            engine.play(links[linkAt])
            return
        }
        engine.stop()
        links = []
        Task {
            let outcome = try? await server?.radioDead(uuid: current.uuid)
            // He stopped it, or began another, while the server looked for one.
            guard station == current, links.isEmpty else { return }
            guard let next = outcome?.radio, next.station != nil else {
                stop()
                return
            }
            station = nil   // a fresh start even when the server hands back the same station
            apply(next)
        }
    }

    /// Once a second while on: the sleep timer, the quiet limit, the poll.
    func tick() {
        guard station != nil else { return }
        let t = now()
        if let stopAt, t >= stopAt, !fading {
            fadeOut()
        } else if t.timeIntervalSince(lastTalk) > Self.quietLimit {
            stop()
        } else if t.timeIntervalSince(lastPoll) >= Self.pollEvery {
            Task { await poll() }
        }
    }

    /// What plays now, from the server: the robot took it, or it was stopped elsewhere.
    func poll() async {
        guard station != nil, let server else { return }
        lastPoll = now()
        do {
            if let playing = try await server.radioNow() { apply(playing) } else { stop() }   // stopped elsewhere
        } catch {
            return   // no answer: it plays on, and the next poll asks again
        }
    }

    private func fadeOut() {
        fading = true
        let steps = 10
        Task {
            for i in stride(from: steps - 1, through: 0, by: -1) {
                try? await Task.sleep(for: .seconds(Self.sleepFade / Double(steps)))
                guard fading else { return }
                engine.volume = level * Float(i) / Float(steps)
            }
            if fading { stop() }
        }
    }

    private func setVolume() {
        guard !fading else { return }
        engine.volume = level
    }

    /// Playback, mixed with nothing else: a call or a reply read aloud sets its own and gives it back.
    private func activateSession() {
        let session = AVAudioSession.sharedInstance()
        guard !GeminiLiveManager.shared.inCall else { return }
        try? session.setCategory(.playback, mode: .default)
        try? session.setActive(true)
    }

    /// For a call or a reply read aloud that is done with the audio session: keep it for the radio.
    func keepSession() {
        guard isPlaying else { return }
        activateSession()
    }
}

/// `AVPlayer` with the radio's two ways to die: a failed item, or one stalled for `stallLimit`.
@MainActor
final class AVRadioEngine: RadioEngine {
    private let player = AVPlayer()
    private var watch: [NSKeyValueObservation] = []
    private var stall: Task<Void, Never>?
    var onDead: (() -> Void)?

    var volume: Float {
        get { player.volume }
        set { player.volume = newValue }
    }

    func play(_ url: URL) {
        stop()
        let item = AVPlayerItem(url: url)
        watch = [
            item.observe(\.status) { [weak self] item, _ in
                guard item.status == .failed else { return }
                Task { @MainActor in self?.onDead?() }
            },
            player.observe(\.timeControlStatus) { [weak self] player, _ in
                let waiting = player.timeControlStatus == .waitingToPlayAtSpecifiedRate
                Task { @MainActor in self?.stalled(waiting) }
            },
        ]
        player.replaceCurrentItem(with: item)
        player.play()
    }

    func stop() {
        stall?.cancel()
        stall = nil
        watch = []
        player.pause()
        player.replaceCurrentItem(with: nil)
    }

    private func stalled(_ waiting: Bool) {
        stall?.cancel()
        guard waiting else { return }
        stall = Task { [weak self] in
            try? await Task.sleep(for: .seconds(RadioPlayer.stallLimit))
            guard !Task.isCancelled else { return }
            self?.onDead?()
        }
    }
}
