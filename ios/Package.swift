// swift-tools-version:5.9
// The layout engine on its own (`SandyApp/Features/Layout/Engine`, Foundation only), so its tests
// run with `swift test` on CI's Mac without a simulator. The app compiles the same files into
// itself through the Xcode project; this package is only for the tests.
import PackageDescription

let package = Package(
    name: "SandyLayoutEngine",
    platforms: [.macOS(.v13), .iOS(.v17)],
    targets: [
        .target(name: "SandyLayoutEngine", path: "SandyApp/Features/Layout/Engine"),
        .testTarget(name: "SandyLayoutEngineTests", dependencies: ["SandyLayoutEngine"],
                    path: "SandyLayoutEngineTests"),
    ]
)
