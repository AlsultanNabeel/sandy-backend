import MetalKit
import SwiftUI
import XCTest
@testable import SandyApp

extension ScreenSnapshots {
    func testAFirstLook() async throws {
        StubNetwork.install(Self.robotAnswers(online: true))
        LanguageManager.shared.setLang(.ar)
        for round in 0..<2 {
            let state = AppState()
            let root = NavigationStack { RobotView() }
                .background(SandyBackground())
                .environmentObject(state).environmentObject(LanguageManager.shared)
                .environment(\.layoutDirection, .rightToLeft).preferredColorScheme(.dark)
            let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
            let window = UIWindow(windowScene: scene)
            window.frame = CGRect(x: 0, y: 0, width: 393, height: 700)
            window.windowLevel = .alert + 1
            window.rootViewController = UIHostingController(rootView: root)
            window.makeKeyAndVisible()
            let start = CACurrentMediaTime()
            for second in [1.0, 2, 4, 6, 9, 14] {
                try await Task.sleep(for: .seconds(max(0, second - (CACurrentMediaTime() - start))))
                let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
                    window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
                }
                let name = "first\(round)-\(Int(second))"
                try XCTUnwrap(image.pngData()).write(to: URL(fileURLWithPath: "/tmp/snaps/\(name).png"))
                for v in Self.all(window) {
                    print("LOOK \(name) at \(CACurrentMediaTime() - start) app \(UIApplication.shared.applicationState.rawValue) scene \(scene.activationState.rawValue) paused \(v.isPaused) bounds \(v.bounds) drawable \(v.drawableSize) in \(v.window != nil) device \(v.convert(v.bounds, to: nil))")
                }
            }
            window.isHidden = true
        }
    }

    private static func all(_ view: UIView) -> [MTKView] {
        (view as? MTKView).map { [$0] } ?? view.subviews.flatMap(all)
    }
}
