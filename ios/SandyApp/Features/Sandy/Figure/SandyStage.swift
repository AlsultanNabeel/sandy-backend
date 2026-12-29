import MetalKit
import SwiftUI

/// What she is asked to play once over her mood: a small move or a scene of real work. Ask for the
/// same one again with a new `id`.
struct SandyPlay: Equatable {
    let name: String
    let id: Int
    /// Longer than its own length, the part of it that can repeat does.
    var seconds = 0.0
}

/// Her, moving. One rig lives as long as the view does, so every change of mood is a movement.
struct SandyStage: UIViewRepresentable {
    let painter: SandyPainter
    var mood: String
    var play: SandyPlay?
    var part: SandyPicture.Part
    var ground: SandyPicture.Ground
    /// How loud her voice is right now, 0...1; asked for each frame.
    var loudness: () -> Double
    /// She keeps to the still pose and only the light of her voice follows it (Reduce Motion).
    var onlyVoice: Bool

    func makeUIView(context: Context) -> SandyStageView { SandyStageView(self) }

    func updateUIView(_ view: SandyStageView, context: Context) { view.show(self) }
}

final class SandyStageView: MTKView, MTKViewDelegate {
    /// The most pixels across: more of them cost time and nobody sees them.
    private static let most: CGFloat = 780
    /// A frame that takes longer than this gets fewer pixels, down to half of them each way.
    private static let slow = 0.011, fewest: CGFloat = 0.5

    private var stage: SandyStage
    private var rig: SandyRig
    private var life = SandyLife()
    private var last: CFTimeInterval?
    private var sharpness: CGFloat = 1

    init(_ stage: SandyStage) {
        self.stage = stage
        rig = SandyRig(mood: stage.mood)
        super.init(frame: .zero, device: stage.painter.device)
        colorPixelFormat = SandyPainter.format
        clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        framebufferOnly = true
        isOpaque = false
        backgroundColor = .clear
        isUserInteractionEnabled = false
        autoResizeDrawable = false
        delegate = self
        if let play = stage.play { rig.move(play.name, seconds: play.seconds) }
    }

    @available(*, unavailable)
    required init(coder: NSCoder) { fatalError("made in code only") }

    func show(_ new: SandyStage) {
        if new.mood != stage.mood { rig.play(new.mood) }
        if new.play != stage.play, let play = new.play { rig.move(play.name, seconds: play.seconds) }
        stage = new
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        fit()
    }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        // Off the screen she stands still and costs nothing; back on it she goes on from there.
        isPaused = window == nil
        last = nil
        fit()
    }

    private func fit() {
        let scale = window?.screen.scale ?? traitCollection.displayScale
        let side = min(bounds.width * max(scale, 1), Self.most) * sharpness
        guard side >= 1 else { return }
        drawableSize = CGSize(width: side.rounded(), height: side.rounded())
        // Big, she moves as smoothly as the screen does; small, half of that looks the same.
        preferredFramesPerSecond = bounds.width > 100 ? 60 : 30
    }

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        let now = CACurrentMediaTime()
        rig.loudness = stage.loudness()
        rig.step(now - (last ?? now))
        if let move = life.move(at: rig.time, act: rig.act) { rig.move(move) }
        last = now
        var frame = rig.frame()
        if stage.onlyVoice { frame = .still(stage.mood, voice: frame) }
        let picture = SandyPicture(frame, part: stage.part, pixels: Int(drawableSize.width), ground: stage.ground,
                                   poses: rig.poses)
        stage.painter.draw(picture, in: self) { [weak self] seconds in
            guard seconds > Self.slow else { return }
            Task { @MainActor in self?.useFewerPixels() }
        }
    }

    private func useFewerPixels() {
        guard sharpness > Self.fewest else { return }
        sharpness = max(sharpness * 0.96, Self.fewest)
        fit()
    }
}

@MainActor extension SandyFrame {
    /// The second of a mood that shows it best. With a `voice`, her light follows that frame's.
    static func still(_ mood: String, voice: SandyFrame? = nil) -> SandyFrame {
        var frame = stills[mood] ?? make(mood)
        stills[mood] = frame
        if let voice {
            frame.voice = voice.voice
            frame.talk = voice.talk
            frame.said = voice.said
        }
        return frame
    }

    private static var stills: [String: SandyFrame] = [:]

    private static func make(_ mood: String) -> SandyFrame {
        var rig = SandyRig(mood: mood)
        rig.loudness = 0.6
        for _ in 0..<Int(rig.mood.still / SandyRig.tick) { rig.step(SandyRig.tick) }
        return rig.frame()
    }
}
