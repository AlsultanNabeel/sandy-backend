import AVFoundation
import Combine
import Foundation

/// يقرأ ردود ساندي: WAV الخادم (جيميني) بـ `AVAudioPlayer`، وإلا صوت الجهاز.
/// ما في خاصية منشورة عن قصد: `ChatView` ماسكه كـ `@StateObject` وأي نشر بيعيد رسم الشات.
/// The audio session is the app's one: a reply is not read during a live call (switching it to
/// playback silenced the call's mic), and once read it is given back, so music ducked under it
/// comes back up.
@MainActor
final class SpeechManager: NSObject, ObservableObject {

    private let synth = AVSpeechSynthesizer()
    private var player: AVAudioPlayer?
    /// Whether a live call holds the audio session (a seam for tests).
    private let callActive: @MainActor () -> Bool

    init(callActive: @escaping @MainActor () -> Bool = { GeminiLiveManager.shared.inCall }) {
        self.callActive = callActive
        super.init()
        synth.delegate = self
    }

    /// Her voice for a reply, on its way: `stopSpeaking` ends it, so an old reply is never read
    /// over the next one or after the chat was left.
    private var fetching: Task<Void, Never>?

    /// Another piece of the reply follows: the session is kept between the two.
    private var more = false

    /// Reads the whole of `text` in her voice, a piece at a time (`voice` fetches one, the next
    /// while this one plays), else what is left of it in the phone's own.
    func readReply(_ text: String, localeID: String, voice: @escaping (String) async -> Data?) {
        fetching?.cancel()
        let pieces = SpokenReply.pieces(text)
        fetching = Task { @MainActor [weak self] in
            for (n, piece) in pieces.enumerated() {
                let wav = await voice(piece)
                while !Task.isCancelled, self?.playing == true { try? await Task.sleep(for: .milliseconds(100)) }
                guard !Task.isCancelled, let self else { return }
                self.more = wav != nil && n + 1 < pieces.count && !self.callActive()
                self.playReply(wav: wav, fallbackText: wav == nil ? pieces[n...].joined(separator: "\n") : piece,
                               localeID: localeID)
                guard self.more else { return }
            }
        }
    }

    private var playing: Bool { player != nil || synth.isSpeaking }

    func playReply(wav: Data?, fallbackText: String, localeID: String) {
        guard !callActive() else {
            release()   // a call that began between two pieces
            return
        }
        // `.duckOthers` lowers other apps only: the app's own radio is lowered here.
        RadioPlayer.shared.duck("speech", true)
        if let wav, playAudio(wav) { return }
        speakFallback(fallbackText, localeID: localeID)
    }

    func stopSpeaking() {
        fetching?.cancel()
        let was = more || playing
        more = false
        player?.stop()
        player = nil
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        if was { release() }
    }

    /// Done reading: the session goes back, and other apps' sound with it.
    private func release() {
        guard !playing, !more else { return }
        RadioPlayer.shared.duck("speech", false)
        // A call began meanwhile: the session is the call's.
        guard !callActive() else { return }
        // The radio plays on: the session stays, as its own playback.
        if RadioPlayer.shared.isPlaying {
            RadioPlayer.shared.keepSession()
        } else {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    private func playAudio(_ data: Data) -> Bool {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        try? session.setActive(true)
        do {
            let p = try AVAudioPlayer(data: data)
            p.delegate = self
            p.prepareToPlay()
            player = p
            p.play()
            return true
        } catch {
            return false
        }
    }

    private func speakFallback(_ text: String, localeID: String) {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else {
            release()   // nothing to read: the radio comes back up
            return
        }

        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        try? session.setActive(true)

        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        let u = AVSpeechUtterance(string: clean)
        u.voice = bestVoice(for: localeID)
        u.rate = AVSpeechUtteranceDefaultSpeechRate
        u.pitchMultiplier = 1.05
        synth.speak(u)
    }

    private func bestVoice(for localeID: String) -> AVSpeechSynthesisVoice? {
        if let v = AVSpeechSynthesisVoice(language: localeID) { return v }
        let prefix = String(localeID.prefix(2))
        return AVSpeechSynthesisVoice.speechVoices().first { $0.language.hasPrefix(prefix) }
    }
}

// MARK: - AVAudioPlayerDelegate

extension SpeechManager: AVAudioPlayerDelegate {
    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        let finished = ObjectIdentifier(player)
        Task { @MainActor in
            if let current = self.player, ObjectIdentifier(current) == finished {
                self.player = nil
                self.release()
            }
        }
    }
}

// MARK: - AVSpeechSynthesizerDelegate

extension SpeechManager: AVSpeechSynthesizerDelegate {
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in self.release() }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        Task { @MainActor in self.release() }
    }
}
