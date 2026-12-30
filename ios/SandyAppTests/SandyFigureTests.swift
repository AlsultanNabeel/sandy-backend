import XCTest
@testable import SandyApp

/// Sandy as she is drawn in the app: every pose of the table can be played, her voice drives her
/// light only while she talks, and the shader draws her over her home and over the app's own screen.
@MainActor
final class SandyFigureTests: XCTestCase {
    private let poses = SandyPoses.shared

    private func run(_ rig: inout SandyRig, _ seconds: Double) {
        for _ in 0..<Int(seconds / SandyRig.tick) { rig.step(SandyRig.tick) }
    }

    private func finite(_ picture: SandyPicture) -> Bool {
        picture.rows.allSatisfy { $0.x.isFinite && $0.y.isFinite && $0.z.isFinite && $0.w.isFinite }
    }

    private func picture(_ rig: SandyRig) -> SandyPicture {
        SandyPicture(rig.frame(), part: .all, pixels: 100, ground: .home, poses: poses)
    }

    // MARK: The table

    func testEveryMoodTheRobotCanShowHasAPoseOfItsOwn() {
        for mood in SandyMood.all + ["listening", "speaking"] {
            XCTAssertNotNil(poses.moods[mood], "no pose for \(mood)")
        }
        XCTAssertEqual(poses.mood("one a newer server knows").name, "idle")
    }

    func testAMoodLastsAndAMoveGoesBackToIt() {
        for name in poses.moods.keys {
            var rig = SandyRig(mood: name)
            run(&rig, 12)
            XCTAssertEqual(rig.act.name, name, "\(name) ended by itself")
            XCTAssertTrue(finite(picture(rig)), "\(name) has a number that is none")
        }
        for (name, act) in poses.moves.merging(poses.scenes, uniquingKeysWith: { a, _ in a }) {
            var rig = SandyRig(mood: "calm")
            rig.move(name)
            XCTAssertEqual(rig.act.name, name)
            run(&rig, (act.length ?? 0) + 0.1)
            XCTAssertEqual(rig.act.name, "calm", "\(name) never ended")
            XCTAssertTrue(finite(picture(rig)), "\(name) has a number that is none")
        }
    }

    func testAnUnknownMoveChangesNothing() {
        var rig = SandyRig(mood: "sad")
        rig.move("one a newer server knows")
        XCTAssertEqual(rig.act.name, "sad")
    }

    func testTheRowsAreTheShaders() {
        XCTAssertEqual(picture(SandyRig()).rows.count, SandyPicture.rowCount)
        XCTAssertEqual(picture(SandyRig()).said.count, SandyRig.saidCount)
        for (name, drawing) in poses.drawings {
            XCTAssertLessThanOrEqual(drawing.points.count, SandyPicture.lineCount, "\(name) has too many points")
        }
    }

    func testShePlaysASmallMoveNowAndThenOnlyWhileSheRests() {
        for name in SandyLife.moves { XCTAssertNotNil(poses.moves[name], "no small move \(name)") }
        var life = SandyLife(), played: [String] = [], time = 0.0
        while played.count < 40, time < 40 * SandyLife.every.upperBound + 40 {
            if let move = life.move(at: time, act: poses.idle) { played.append(move) }
            time += 1
        }
        XCTAssertEqual(played.count, 40)
        XCTAssertFalse(zip(played, played.dropFirst()).contains(where: ==), "the same one twice running")
        for second in 0..<300 {
            XCTAssertNil(life.move(at: time + Double(second), act: poses.mood("listening")))
        }
    }

    // MARK: Her voice

    func testHerVoiceIsHerLightOnlyWhileSheTalks() {
        var talking = SandyRig(mood: "speaking")
        talking.loudness = 0.8
        run(&talking, 1)
        XCTAssertGreaterThan(talking.frame().voice, 0.6)
        XCTAssertGreaterThan(talking.frame().talk, 0.9)
        talking.loudness = 0
        run(&talking, 3)
        XCTAssertLessThan(talking.frame().voice, 0.05)
        var listening = SandyRig(mood: "listening")
        listening.loudness = 0.8
        run(&listening, 1)
        XCTAssertLessThan(listening.frame().voice, 0.05, "she lights up from a voice that is not hers")
    }

    func testWithReducedMotionOnlyHerVoiceMoves() {
        var rig = SandyRig(mood: "speaking")
        rig.loudness = 0.9
        run(&rig, 0.7)
        let still = SandyFrame.still("speaking"), lit = SandyFrame.still("speaking", voice: rig.frame())
        XCTAssertEqual(lit.voice, rig.frame().voice)
        XCTAssertEqual(lit.left.hand, still.left.hand)
        XCTAssertEqual(lit.head, still.head)
        XCTAssertNotEqual(rig.frame().left.hand, still.left.hand)
    }

    // MARK: The drawing

    /// The colour of a point of a still picture, 0...1 across and down, alpha last.
    private func colour(_ image: UIImage, _ x: Double, _ y: Double) throws -> SIMD4<Double> {
        let bitmap = try XCTUnwrap(image.cgImage), bytes = try XCTUnwrap(bitmap.dataProvider?.data as Data?)
        let at = Int(y * Double(bitmap.height)) * bitmap.bytesPerRow + Int(x * Double(bitmap.width)) * 4
        // Little endian, alpha first: blue, green, red, alpha.
        return SIMD4(Double(bytes[at + 2]), Double(bytes[at + 1]), Double(bytes[at]), Double(bytes[at + 3])) / 255
    }

    func testTheShaderDrawsHer() throws {
        let painter = try XCTUnwrap(SandyPainter.shared, "nothing to draw with")
        let calm = try XCTUnwrap(painter.still("calm", .all, ground: .screen, pixels: 200))
        let body = try colour(calm, 0.5, 0.75), corner = try colour(calm, 0.02, 0.02)
        XCTAssertGreaterThan(body.w, 0.95, "she can be seen through")
        XCTAssertGreaterThan(body.z, 0.5, "she is not blue")
        XCTAssertLessThan(corner.w, 0.1, "there is something behind her on the app's own screen")
        let love = try XCTUnwrap(painter.still("love", .all, ground: .home, pixels: 200))
        let heart = try colour(love, 0.5, 0.72)
        XCTAssertGreaterThan(heart.x, 0.6, "no heart in her hands")
        XCTAssertTrue(painter.still("calm", .all, ground: .screen, pixels: 200) === calm, "drawn twice")
    }
}
