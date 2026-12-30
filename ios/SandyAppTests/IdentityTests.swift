import SwiftUI
import UIKit
import XCTest
@testable import SandyApp

/// Her identity as values: words that read on their grounds, the letters that ship with the app,
/// and the light round the screen (`BRAND.md`).
@MainActor
final class IdentityTests: XCTestCase {
    /// How far apart two colours are to the eye (WCAG 2.2), 1 to 21.
    private func contrast(_ a: Color, _ b: Color) -> Double {
        func light(_ colour: Color) -> Double {
            var (red, green, blue, alpha): (CGFloat, CGFloat, CGFloat, CGFloat) = (0, 0, 0, 0)
            UIColor(colour).getRed(&red, green: &green, blue: &blue, alpha: &alpha)
            let line = [red, green, blue].map { part -> Double in
                let v = Double(part)
                return v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
            }
            return 0.2126 * line[0] + 0.7152 * line[1] + 0.0722 * line[2]
        }
        let (one, two) = (light(a), light(b))
        return (max(one, two) + 0.05) / (min(one, two) + 0.05)
    }

    func testWordsReadOnEveryGround() {
        let grounds = [Theme.Colors.home, Theme.Colors.surface1, Theme.Colors.surface2]
        let words = [Theme.Colors.eye, Theme.Colors.text, Theme.Colors.quiet, Theme.Colors.ice, Theme.Colors.warning]
        for ground in grounds {
            for word in words { XCTAssertGreaterThanOrEqual(contrast(word, ground), 4.5, "\(word) on \(ground)") }
        }
        for fill in [Theme.Colors.body, Theme.Colors.bodyEnd] {
            XCTAssertGreaterThanOrEqual(contrast(Theme.Colors.eye, fill), 4.5, "the main button's words")
        }
    }

    func testHerLettersShipWithTheApp() {
        for face in Theme.Typography.Face.allCases {
            XCTAssertNotNil(UIFont(name: face.rawValue, size: 17), "\(face.rawValue) is not in the app")
        }
        XCTAssertNotNil(Bundle.main.url(forResource: "ReadexPro-OFL", withExtension: "txt"), "the letters' licence")
    }

    // MARK: - The light round the screen

    func testACallsLightSaysWhatSheDoes() {
        func light(_ phase: GeminiLiveManager.Phase, working: Bool = false, muted: Bool = false) -> LightMood? {
            LightMood.ofCall(phase, working: working, muted: muted)
        }
        XCTAssertNil(light(.idle), "no call says nothing")
        XCTAssertEqual(light(.connecting), .idle)
        XCTAssertEqual(light(.listening), .listening)
        XCTAssertEqual(light(.listening, working: true), .thinking)
        XCTAssertEqual(light(.listening, muted: true), .idle, "she does not hear him while he is muted")
        XCTAssertEqual(light(.speaking), .speaking)
    }

    func testTheCallLeadsThenTheChat() {
        let light = SandyLight()
        light.show(.thinking, from: .ask)
        light.show(.speaking, from: .chat)
        XCTAssertEqual(light.mood, .speaking)
        light.show(.listening, from: .call)
        XCTAssertEqual(light.mood, .listening)
        light.show(nil, from: .call)
        XCTAssertEqual(light.mood, .speaking)
        light.show(nil, from: .chat)
        XCTAssertEqual(light.mood, .thinking)
        light.show(nil, from: .ask)
        XCTAssertEqual(light.mood, .idle)
    }

    /// A call that rests does not hide what the chat is doing.
    func testAQuietSourceDoesNotHideABusyOne() {
        let light = SandyLight()
        light.show(.idle, from: .call)
        light.show(.thinking, from: .chat)
        XCTAssertEqual(light.mood, .thinking)
    }

    func testTheCornersAreThePhonesOwn() {
        XCTAssertEqual(ScreenCorners.radius(pixels: CGSize(width: 750, height: 1334)), 0)
        XCTAssertEqual(ScreenCorners.radius(pixels: CGSize(width: 1179, height: 2556)), 55)
        XCTAssertEqual(ScreenCorners.radius(pixels: CGSize(width: 2556, height: 1179)), 55, "on its side")
        XCTAssertEqual(ScreenCorners.radius(pixels: CGSize(width: 1, height: 1)), 62, "a phone not known yet")
    }

    // MARK: - Pieces

    func testACodeIsItsSixDigits() {
        XCTAssertEqual(CodeField.digits("12 34-56"), "123456")
        XCTAssertEqual(CodeField.digits("١٢٣٤٥٦"), "123456")
        XCTAssertEqual(CodeField.digits("1234567"), "123456")
        XCTAssertEqual(CodeField.digits("abc"), "")
    }
}
