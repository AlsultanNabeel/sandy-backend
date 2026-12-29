import SwiftUI
import XCTest
@testable import SandyApp

/// Sandy herself, drawn like the other screens: at every size on a light and a dark screen, in her
/// home, and in a call.
extension ScreenSnapshots {
    func testSandy() async throws {
        let moods = ["idle", "happy", "thinking", "love", "sad", "sleepy"]
        let row = GridItem(.flexible())
        for look in [ColorScheme.light, .dark] {
            try await snap("sandy-\(look == .light ? "light" : "dark")", .ar, height: 1000, VStack(spacing: 24) {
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
            .frame(maxHeight: .infinity)
            .background(Theme.Colors.background)
            .environment(\.colorScheme, look))
        }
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
}
