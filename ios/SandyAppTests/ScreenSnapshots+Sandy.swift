import SwiftUI
import XCTest
@testable import SandyApp

/// Sandy herself, drawn like the other screens: at every size, in her home, in a call, and her light
/// round the screen.
extension ScreenSnapshots {
    func testSandy() async throws {
        let moods = ["idle", "happy", "thinking", "love", "sad", "sleepy"]
        let row = GridItem(.flexible())
        try await snap("sandy", .ar, height: 1000, VStack(spacing: 24) {
            HStack(spacing: 12) {
                ForEach([28.0, 36, 46], id: \.self) { SandyAvatar(size: $0) }
                SandyAvatar(size: 46, mood: "listening")
                SandyAvatar(size: 46, mood: "thinking", moves: false)
            }
            LazyVGrid(columns: [row, row, row], spacing: 40) {
                ForEach(moods, id: \.self) { SandyFigure(size: 100, mood: $0) }
            }
            SandyFigure(size: 220, mood: "big_happy", moves: false)
        }
        .padding(24)
        .frame(maxHeight: .infinity))
        try await snap("sandy-home", .ar, height: 1400, VStack(spacing: 12) {
            ForEach(["listening", "speaking", "proud"], id: \.self) { mood in
                HStack(spacing: 12) {
                    SandyFigure(size: 180, look: .home, mood: mood, loudness: { 0.7 })
                    SandyFigure(size: 180, look: .home, mood: mood, moves: false)
                }
            }
            SandyFigure(size: 370, look: .home, play: SandyPlay(name: "reminder_added", id: 1))
        })
    }

    /// The call screen, as the server's frames move it.
    func testCall() async throws {
        let call = GeminiLiveManager.shared
        call.begin(baseURL: "", token: "")
        defer { call.stop() }
        for (name, phase, working) in [("listening", GeminiLiveManager.Phase.listening, false),
                                       ("working", .listening, true), ("speaking", .speaking, false)] {
            call.phase = phase
            call.working = working
            try await snap("call-\(name)", .ar, LiveVoiceView())
        }
    }

    /// Her light in its four colours, on the screen's edge.
    func testEdgeLight() async throws {
        for (name, mood) in [("idle", LightMood.idle), ("listening", .listening), ("thinking", .thinking),
                             ("speaking", .speaking)] {
            try await snap("edge-\(name)", .ar, EdgeLightShown(mood: mood).ignoresSafeArea())
        }
    }
}

private struct EdgeLightShown: UIViewRepresentable {
    let mood: LightMood

    func makeUIView(context: Context) -> EdgeLightView { EdgeLightView() }
    func updateUIView(_ view: EdgeLightView, context: Context) { view.show(mood) }
}
