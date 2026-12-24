import SwiftUI
import UIKit

/// The app stands upright everywhere but on the screen that shows Sandy's browser, which turns
/// with the phone. Only when the phone's own rotation lock is off: nothing here turns the screen,
/// it only lets the system do it (`AppDelegate.application(_:supportedInterfaceOrientationsFor:)`).
@MainActor
enum Orientation {
    /// Screens on show that may turn; more than one when one is pushed over another.
    private(set) static var turning = 0

    static var allowed: UIInterfaceOrientationMask { turning > 0 ? .allButUpsideDown : .portrait }

    static func began() {
        turning += 1
        update()
    }

    /// The screen left: back upright at once if it was turned.
    static func ended() {
        turning = max(0, turning - 1)
        update()
    }

    private static func update() {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        for scene in scenes {
            scene.keyWindow?.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
            if turning == 0, scene.interfaceOrientation.isLandscape {
                scene.requestGeometryUpdate(.iOS(interfaceOrientations: .portrait))
            }
        }
    }
}

/// Pinch to make the page bigger, drag to move round it while it is, a double tap for its own
/// size again. The page underneath keeps its own taps when he has the control.
struct Zoom: Equatable {
    static let most: CGFloat = 4
    var scale: CGFloat = 1
    var offset: CGSize = .zero

    /// Never smaller than the page itself, nor past `most`; at its own size it is where it was.
    mutating func pinched(to scale: CGFloat) {
        self.scale = min(Self.most, max(1, scale))
        if self.scale == 1 { offset = .zero }
    }

    /// Moved, but never so far that past the page's edge shows (``size`` is the view's).
    mutating func moved(to offset: CGSize, in size: CGSize) {
        let x = size.width * (scale - 1) / 2
        let y = size.height * (scale - 1) / 2
        self.offset = CGSize(width: min(x, max(-x, offset.width)), height: min(y, max(-y, offset.height)))
    }
}

struct Zoomable: ViewModifier {
    @State private var zoom = Zoom()
    @State private var from = Zoom()

    func body(content: Content) -> some View {
        GeometryReader { geo in
            // A frame of its own takes the pinch even when the page under it takes no touch.
            ZStack { content.scaleEffect(zoom.scale).offset(zoom.offset) }
                .frame(width: geo.size.width, height: geo.size.height)
                .clipped()
                .contentShape(Rectangle())
                .simultaneousGesture(MagnifyGesture()
                    .onChanged { value in
                        zoom.pinched(to: from.scale * value.magnification)
                        zoom.moved(to: zoom.offset, in: geo.size)
                    }
                    .onEnded { _ in from = zoom })
                .simultaneousGesture(DragGesture(minimumDistance: 10)
                    .onChanged { value in
                        guard from.scale > 1 else { return }
                        zoom.moved(to: CGSize(width: from.offset.width + value.translation.width,
                                              height: from.offset.height + value.translation.height), in: geo.size)
                    }
                    .onEnded { _ in from = zoom }, including: zoom.scale > 1 ? .all : .subviews)
                .simultaneousGesture(TapGesture(count: 2).onEnded {
                    zoom = Zoom()
                    from = zoom
                })
        }
    }
}

extension View {
    /// Pinch to zoom, on this view alone.
    func zoomable() -> some View { modifier(Zoomable()) }

    /// While on show, the app may turn with the phone.
    func turnsWithThePhone() -> some View {
        onAppear { Orientation.began() }.onDisappear { Orientation.ended() }
    }
}
