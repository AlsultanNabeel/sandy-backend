import SwiftUI
import UIKit

/// What the light round the screen says about Sandy. The words on the screen always say it too.
enum LightMood: Equatable {
    /// Blue and faint: she is here.
    case idle
    /// White: she hears him.
    case listening
    /// Red: she works on it.
    case thinking
    /// Blue and strong, moving with her voice.
    case speaking

    var colour: UIColor {
        switch self {
        case .idle, .speaking: return UIColor(red: 43 / 255, green: 130 / 255, blue: 251 / 255, alpha: 1)
        case .listening: return UIColor(red: 236 / 255, green: 242 / 255, blue: 1, alpha: 1)
        case .thinking: return UIColor(red: 1, green: 58 / 255, blue: 48 / 255, alpha: 1)
        }
    }

    var strength: Float {
        switch self {
        case .idle: return 0.45
        case .speaking: return 0.9
        case .listening, .thinking: return 0.8
        }
    }
}

extension LightMood {
    /// In a call: white while she listens, red while she works on it, blue with her voice.
    static func ofCall(_ phase: GeminiLiveManager.Phase, working: Bool, muted: Bool) -> LightMood? {
        switch phase {
        case .idle: return nil
        case .connecting: return .idle
        case .listening: return working ? .thinking : muted ? .idle : .listening
        case .speaking: return .speaking
        }
    }
}

/// Whoever knows what she is doing says it here, and takes it back when it is over: a call, the
/// chat, a quick ask. The call leads, then the chat.
@MainActor
final class SandyLight: ObservableObject {
    static let shared = SandyLight()

    enum Source: Int, CaseIterable { case call, chat, ask }

    @Published private(set) var mood = LightMood.idle
    /// How loud her voice is right now, 0...1, while she speaks.
    var loudness: () -> Double = { 0 }
    private var said: [Source: LightMood] = [:]

    func show(_ mood: LightMood?, from source: Source) {
        said[source] = mood
        let now = Source.allCases.compactMap { said[$0] }.first { $0 != .idle } ?? .idle
        if now != self.mood { self.mood = now }
    }
}

/// The corners of the phone's own screen. iOS keeps the number to itself, so it is looked up by the
/// screen's real pixels; a phone not in the list gets the newest one's.
enum ScreenCorners {
    private static let known: [Int: CGFloat] = [
        750 * 1334: 0,                              // SE: square corners
        1125 * 2436: 39, 1242 * 2688: 39,           // X, XS, 11 Pro and their Max
        828 * 1792: 41.5,                           // XR, 11
        1080 * 2340: 44,                            // 12 mini, 13 mini
        1170 * 2532: 47.33, 1284 * 2778: 53.33,     // 12 to 14, 16e, and the large ones
        1179 * 2556: 55, 1290 * 2796: 55,           // 14 Pro, 15, 16, and the large ones
        1206 * 2622: 62, 1320 * 2868: 62, 1260 * 2736: 62,  // 16 Pro, 17, their Max, Air
    ]

    static func radius(pixels: CGSize) -> CGFloat {
        let short = Int(min(pixels.width, pixels.height)), long = Int(max(pixels.width, pixels.height))
        return known[short * long] ?? 62
    }
}

/// The light itself, over everything the app shows (sheets too), on the screen's very edge. It is
/// one picture made for this screen's size and corners, so while it rests or breathes it costs the
/// phone nothing but showing it.
final class EdgeLightView: UIView {
    /// How far each of its two rings reaches in, and how strong it is: near and clear, far and faint.
    private static let rings: [(reach: CGFloat, alpha: CGFloat)] = [(14, 0.5), (34, 0.3)]
    private static let fade = 0.6, breath = 4.0

    private let light = CALayer()
    private var mood = LightMood.idle
    private var corner: CGFloat = 0
    private var drawnFor: CGSize = .zero
    private var pictures: [UIColor: CGImage] = [:]
    private var voice: CADisplayLink?

    override init(frame: CGRect) {
        super.init(frame: frame)
        isUserInteractionEnabled = false
        backgroundColor = .clear
        layer.addSublayer(light)
        light.opacity = mood.strength
        for name in [UIAccessibility.reduceMotionStatusDidChangeNotification,
                     Notification.Name.NSProcessInfoPowerStateDidChange,
                     UIApplication.willEnterForegroundNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(breathe), name: name, object: nil)
        }
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("made in code only") }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.size != drawnFor, bounds.width > 0 else { return }
        drawnFor = bounds.size
        corner = ScreenCorners.radius(pixels: window?.screen.nativeBounds.size ?? .zero)
        pictures = [:]
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        light.frame = bounds
        light.contents = picture(mood.colour)
        CATransaction.commit()
        breathe()
    }

    func show(_ new: LightMood) {
        guard new != mood else { return }
        mood = new
        CATransaction.begin()
        CATransaction.setAnimationDuration(Self.fade)
        light.contents = picture(new.colour)
        light.opacity = new.strength
        CATransaction.commit()
        breathe()
    }

    /// A slow breath, and with her voice while she speaks. Still under Reduce Motion and in Low
    /// Power Mode.
    @objc private func breathe() {
        DispatchQueue.main.async { [self] in
            light.removeAnimation(forKey: "breath")
            voice?.invalidate()
            voice = nil
            guard !UIAccessibility.isReduceMotionEnabled, !ProcessInfo.processInfo.isLowPowerModeEnabled else { return }
            if mood == .speaking {
                voice = CADisplayLink(target: self, selector: #selector(followVoice))
                voice?.preferredFrameRateRange = CAFrameRateRange(minimum: 15, maximum: 30, preferred: 30)
                voice?.add(to: .main, forMode: .common)
                return
            }
            let breath = CABasicAnimation(keyPath: "opacity")
            breath.fromValue = mood.strength
            breath.toValue = mood.strength * 0.7
            breath.duration = Self.breath / 2
            breath.autoreverses = true
            breath.repeatCount = .infinity
            breath.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            breath.beginTime = CACurrentMediaTime() + Self.fade
            light.add(breath, forKey: "breath")
        }
    }

    @objc private func followVoice() {
        let loud = Float(min(max(SandyLight.shared.loudness(), 0), 1))
        light.opacity = mood.strength * (0.6 + 0.4 * loud)
    }

    private func picture(_ colour: UIColor) -> CGImage? {
        if let known = pictures[colour] { return known }
        // Soft all over, so half the screen's sharpness looks the same.
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1.5
        let image = UIGraphicsImageRenderer(bounds: bounds, format: format).image { drawing in
            let context = drawing.cgContext
            let screen = UIBezierPath(roundedRect: bounds, cornerRadius: corner)
            let around = UIBezierPath(rect: bounds.insetBy(dx: -120, dy: -120))
            around.append(UIBezierPath(roundedRect: bounds, cornerRadius: corner))
            around.usesEvenOddFillRule = true
            screen.addClip()
            for ring in Self.rings {
                context.setShadow(offset: .zero, blur: ring.reach * format.scale,
                                  color: colour.withAlphaComponent(ring.alpha).cgColor)
                UIColor.black.setFill()
                around.fill()
            }
        }.cgImage
        pictures[colour] = image
        return image
    }
}

/// Keeps the light over the app's own window: it is under the clock and the home bar, over every
/// screen and sheet, and nothing on it can be touched.
private struct EdgeLightAnchor: UIViewRepresentable {
    @ObservedObject var light = SandyLight.shared

    final class Anchor: UIView {
        let glow = EdgeLightView()
        private var over: UIWindow?

        override func didMoveToWindow() {
            super.didMoveToWindow()
            guard over == nil, let scene = window?.windowScene else { return }
            let room = UIWindow(windowScene: scene)
            room.windowLevel = .normal + 1
            room.isUserInteractionEnabled = false
            room.backgroundColor = .clear
            let screen = GlowController()
            screen.view = glow
            room.rootViewController = screen
            room.isHidden = false
            over = room
        }
    }

    /// Follows the app's own window in what the status bar looks like and which way up it is.
    private final class GlowController: UIViewController {
        override var preferredStatusBarStyle: UIStatusBarStyle { .lightContent }
        override var supportedInterfaceOrientations: UIInterfaceOrientationMask { Orientation.allowed }
    }

    func makeUIView(context: Context) -> Anchor {
        let view = Anchor()
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: Anchor, context: Context) { view.glow.show(light.mood) }
}

extension View {
    /// Her light round the whole screen; once, at the app's root.
    func edgeLight() -> some View { background(EdgeLightAnchor()) }
}
