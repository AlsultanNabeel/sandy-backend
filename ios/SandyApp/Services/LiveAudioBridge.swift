import Foundation
import AVFoundation
import Network
import SwiftUI
import os

// MARK: - جسر الصوت (خيوط الصوت اللحظية)

/// The call's sound: the mic sent up, her voice played. `onLost` when it stopped and could
/// not start again (an interruption that did not end well).
/// Sendable: the socket's receive runs off the main actor and hands playback to it
/// (`receiveLoop`); the real bridge guards its state with a lock.
protocol LiveAudio: AnyObject, Sendable {
    var send: ((Data) -> Void)? { get set }
    var onMouth: ((CGFloat) -> Void)? { get set }
    var onSpeaking: ((Bool) -> Void)? { get set }
    var onLost: (() -> Void)? { get set }
    /// He muted himself: silence goes up in place of the mic, so the server still hears a turn end.
    func setMuted(_ on: Bool)
    func start(duplex: Bool) throws
    func stop()
    func enqueuePlayback(_ data: Data)
    func flushPlayback()
    func markEndTurn()
}

/// Unchecked Sendable: shared mutable state is guarded by `lock` (taps run on a real-time thread).
final class LiveAudioBridge: LiveAudio, @unchecked Sendable {
    /// Audio graph diagnostics (Console filter: SandyVoice); the server log can't see the phone.
    private static let log = Logger(subsystem: "com.sandy.app", category: "SandyVoice")

    var send: ((Data) -> Void)?
    var onMouth: ((CGFloat) -> Void)?
    var onSpeaking: ((Bool) -> Void)?
    var onLost: (() -> Void)?

    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private var converter: AVAudioConverter?
    private var sendFormat: AVAudioFormat?
    /// Gemini sends 24 kHz mono float. Explicit failure instead of `!` so the crash log says which nil.
    private static func makePlayFormat() -> AVAudioFormat {
        guard let fmt = AVAudioFormat(commonFormat: .pcmFormatFloat32,
                                      sampleRate: 24000, channels: 1,
                                      interleaved: false) else {
            preconditionFailure("AVAudioFormat rejected 24 kHz mono float32")
        }
        return fmt
    }
    private let playFormat = LiveAudioBridge.makePlayFormat()

    private let lock = NSLock()
    /// Echo cancellation on: keep sending while she talks (lets you interrupt). Off: half-duplex.
    private var echoCancelled = false
    private var speaking = false
    private var muted = false
    private var lastPlaybackAt = CFAbsoluteTimeGetCurrent() - 10
    /// The echo canceller has heard least of a reply in its first moments.
    private var replyStartedAt = CFAbsoluteTimeGetCurrent() - 10
    private var pendingBuffers = 0
    /// Bumped by `flushPlayback`; completions of buffers from before a flush must not count down.
    private var generation = 0
    private var started = false
    /// The system took the audio (a phone call, Siri): nothing is sent or played until it ends.
    private var interrupted = false
    private var configObserver: NSObjectProtocol?
    /// Logged once per reply: tells «no sound» apart from «sound going somewhere you can't hear».
    private var renderedThisReply = true

    func setMuted(_ on: Bool) {
        lock.lock(); muted = on; lock.unlock()
    }

    func start(duplex: Bool) throws {
        do {
            try startEngine(duplex: duplex)
        } catch {
            // Taps already on and an engine half up: a failed start leaves nothing behind, or
            // the next call puts a second tap on the bus, which raises.
            stop()
            throw error
        }
    }

    private func startEngine(duplex: Bool) throws {
        let s = AVAudioSession.sharedInstance()
        try s.setCategory(.playAndRecord, mode: .voiceChat,
                          options: [.defaultToSpeaker, .allowBluetooth])
        try s.setActive(true)

        // إلغاء الصدى أول إشي بالمحرّك؛ تفعيله ع المدخل بيفعّله ع المخرج كمان.
        var cancelled = false
        if duplex {
            do {
                try engine.inputNode.setVoiceProcessingEnabled(true)
                cancelled = true
            } catch {
                cancelled = false  // نصف-مزدوج أحسن من صدى
            }
        }
        lock.lock(); echoCancelled = cancelled; interrupted = false; lock.unlock()

        engine.attach(player)

        installMicTap()
        engine.mainMixerNode.installTap(onBus: 0, bufferSize: 1024, format: nil) { [weak self] buf, _ in
            self?.onOutput(buf)
        }

        connectOutput()
        engine.prepare()
        // Started before the engine runs, so a failure on the way is undone by `stop()`.
        lock.lock(); started = true; lock.unlock()
        try engine.start()
        player.play()
        Self.log.notice("started: echoCancel=\(cancelled) \(self.describe(), privacy: .public)")

        // Resume after an interruption (call, Siri, alarm) instead of leaving a silent call open.
        interruptionObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.interruptionNotification,
            object: s, queue: .main
        ) { [weak self] note in
            self?.handleInterruption(note)
        }
        // تغيّر شكل الصوت (سمّاعة، إعادة ضبط) بيوقّف المحرّك وبيضل واقف.
        configObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange,
            object: engine, queue: .main
        ) { [weak self] _ in
            self?.handleConfigurationChange()
        }
    }

    /// Mono tap: with echo cancellation the input reports five channels and the converter
    /// returns silence; the engine downmixes, the converter only changes rate.
    private func installMicTap() {
        let input = engine.inputNode
        let hw = input.outputFormat(forBus: 0)
        guard hw.sampleRate > 0,
              let tapFmt = AVAudioFormat(commonFormat: .pcmFormatFloat32,
                                         sampleRate: hw.sampleRate, channels: 1,
                                         interleaved: false),
              let outFmt = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000,
                                         channels: 1, interleaved: true)
        else { return }
        sendFormat = outFmt
        converter = AVAudioConverter(from: tapFmt, to: outFmt)
        input.installTap(onBus: 0, bufferSize: 2048, format: tapFmt) { [weak self] buf, _ in
            self?.onMic(buf)
        }
    }

    /// Connect the output explicitly with its current format (redone on every config change):
    /// echo cancellation swaps in a voice-processing unit an implicit mixer link may not match.
    private func connectOutput() {
        engine.connect(player, to: engine.mainMixerNode, format: playFormat)
        engine.connect(engine.mainMixerNode, to: engine.outputNode,
                       format: engine.outputNode.inputFormat(forBus: 0))
    }

    private func handleConfigurationChange() {
        lock.lock(); let live = started; lock.unlock()
        guard live else { return }
        Self.log.notice("configuration changed — rewiring: \(self.describe(), privacy: .public)")
        engine.inputNode.removeTap(onBus: 0)
        installMicTap()
        connectOutput()
        engine.prepare()
        if !engine.isRunning {
            do { try engine.start() } catch {
                let reason = error.localizedDescription
                Self.log.error("restart after configuration change failed: \(reason, privacy: .public)")
            }
        }
        playIfRunning()
        Self.log.notice("rewired: \(self.describe(), privacy: .public)")
    }

    private func describe() -> String {
        let route = AVAudioSession.sharedInstance().currentRoute.outputs
            .map { $0.portType.rawValue }.joined(separator: ",")
        return "running=\(engine.isRunning) playing=\(player.isPlaying) "
            + "in=\(engine.inputNode.outputFormat(forBus: 0)) "
            + "mix=\(engine.mainMixerNode.outputFormat(forBus: 0)) "
            + "out=\(engine.outputNode.inputFormat(forBus: 0)) route=\(route)"
    }

    private var interruptionObserver: NSObjectProtocol?

    /// A phone call or Siri takes the audio and stops the engine: she goes quiet and nothing is
    /// sent until it ends; then the call goes on, or, when the sound cannot come back, ends.
    private func handleInterruption(_ note: Notification) {
        guard let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
              let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
        lock.lock(); let live = started; lock.unlock()
        guard live else { return }
        switch type {
        case .began:
            flushPlayback()
            lock.lock(); interrupted = true; lock.unlock()
        case .ended:
            do {
                try AVAudioSession.sharedInstance().setActive(true)
                if !engine.isRunning { try engine.start() }
                lock.lock(); interrupted = false; lock.unlock()
                playIfRunning()
            } catch {
                Self.log.error("resume after interruption failed: \(error.localizedDescription, privacy: .public)")
                onLost?()
            }
        @unknown default:
            break
        }
    }

    /// `play()` on a player whose engine is not running raises; the engine is stopped by an
    /// interruption or a route change, and audio can still arrive then.
    private func playIfRunning() {
        if engine.isRunning, !player.isPlaying { player.play() }
    }

    /// Lets go of everything `start` set up, also after a start that failed halfway.
    func stop() {
        lock.lock()
        started = false
        interrupted = false
        lock.unlock()
        if let o = interruptionObserver {
            NotificationCenter.default.removeObserver(o)
            interruptionObserver = nil
        }
        if let o = configObserver {
            NotificationCenter.default.removeObserver(o)
            configObserver = nil
        }
        engine.inputNode.removeTap(onBus: 0)
        engine.mainMixerNode.removeTap(onBus: 0)
        player.stop()
        if engine.isRunning { engine.stop() }
    }

    private func onMic(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        let sp = speaking
        let duplex = echoCancelled
        let paused = interrupted
        let silent = muted
        let now = CFAbsoluteTimeGetCurrent()
        let sinceOut = now - lastPlaybackAt
        let intoReply = now - replyStartedAt
        lock.unlock()
        if paused { return }
        if duplex {
            // أول ربع ثانية من كل ردّ: إلغاء الصدى لسا ما سمع شي، وصدى أول كلمة ممكن ينحسب مقاطعة.
            if sp && intoReply < 0.25 { return }
        } else {
            // نصف-مزدوج: ما نبعت وهي بتحكي.
            if sp || sinceOut < 0.4 { return }
        }
        guard let frame = convertMic(buffer) else { return }
        send?(silent ? Data(count: frame.count) : frame)
    }

    private func convertMic(_ input: AVAudioPCMBuffer) -> Data? {
        guard let converter, let outFmt = sendFormat else { return nil }
        let ratio = outFmt.sampleRate / input.format.sampleRate
        let capacity = AVAudioFrameCount(Double(input.frameLength) * ratio + 16)
        guard capacity > 0,
              let out = AVAudioPCMBuffer(pcmFormat: outFmt, frameCapacity: capacity) else { return nil }

        var fed = false
        var err: NSError?
        let status = converter.convert(to: out, error: &err) { _, outStatus in
            if fed { outStatus.pointee = .noDataNow; return nil }
            fed = true
            outStatus.pointee = .haveData
            return input
        }
        guard status != .error, out.frameLength > 0, let ch = out.int16ChannelData else { return nil }
        return Data(bytes: ch[0], count: Int(out.frameLength) * 2)
    }

    func enqueuePlayback(_ data: Data) {
        guard let buf = makeBuffer(data) else { return }
        lock.lock()
        // A frame in flight when `stop()` ran, or during an interruption, would `play()` a
        // stopped engine, which raises.
        guard started, !interrupted, engine.isRunning else { lock.unlock(); return }
        lastPlaybackAt = CFAbsoluteTimeGetCurrent()
        pendingBuffers += 1
        let wasSpeaking = speaking
        if !wasSpeaking { replyStartedAt = lastPlaybackAt }
        speaking = true
        let gen = generation
        if !wasSpeaking { renderedThisReply = false }
        lock.unlock()
        if !wasSpeaking {
            onSpeaking?(true)
            Self.log.notice("reply arrived: \(self.describe(), privacy: .public)")
        }

        player.scheduleBuffer(buf) { [weak self] in
            guard let self else { return }
            self.lock.lock()
            // من ردّ انمسح بالمقاطعة.
            guard gen == self.generation else { self.lock.unlock(); return }
            self.pendingBuffers -= 1
            let drained = self.pendingBuffers <= 0
            if drained { self.speaking = false }
            self.lock.unlock()
            if drained {
                self.onSpeaking?(false)
                self.onMouth?(0)
            }
        }
        playIfRunning()
    }

    /// Drop everything queued so she goes quiet now, not at the end of the buffered sentence.
    func flushPlayback() {
        lock.lock()
        guard started else { lock.unlock(); return }
        generation &+= 1
        pendingBuffers = 0
        let was = speaking
        speaking = false
        lock.unlock()
        player.stop()
        playIfRunning()
        if was { onSpeaking?(false) }
        onMouth?(0)
    }

    /// لو القائمة فاضية أصلًا نطفّي الكلام فورًا.
    func markEndTurn() {
        lock.lock()
        let drained = pendingBuffers <= 0
        if drained { speaking = false }
        lock.unlock()
        if drained { onSpeaking?(false); onMouth?(0) }
    }

    private func makeBuffer(_ data: Data) -> AVAudioPCMBuffer? {
        let frames = data.count / 2
        guard frames > 0,
              let buf = AVAudioPCMBuffer(pcmFormat: playFormat, frameCapacity: AVAudioFrameCount(frames))
        else { return nil }
        buf.frameLength = AVAudioFrameCount(frames)
        // Return nil rather than force: a future format change drops audio instead of crashing.
        guard let dst = buf.floatChannelData?[0] else { return nil }
        data.withUnsafeBytes { raw in
            let src = raw.bindMemory(to: Int16.self)
            for i in 0..<frames {
                dst[i] = max(-1, min(1, Float(Int16(littleEndian: src[i])) / 32768.0))
            }
        }
        return buf
    }

    private func onOutput(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        let sp = speaking
        let first = sp && !renderedThisReply
        if first { renderedThisReply = true }
        lock.unlock()
        if first { Self.log.notice("output is rendering her reply") }
        guard sp, let ch = buffer.floatChannelData else { return }
        let n = Int(buffer.frameLength)
        guard n > 0 else { return }
        let p = ch[0]
        var sum: Float = 0
        for i in 0..<n { sum += p[i] * p[i] }
        let rms = sqrt(sum / Float(n))
        // RMS → فتحة فم ٠..١.
        let level = CGFloat(min(1.0, max(0.0, rms * 7.0)))
        onMouth?(level)
    }
}
