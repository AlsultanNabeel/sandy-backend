import XCTest
@testable import SandyApp

/// Phase six on the phone: a command plays, changes or stops the station; a dead link moves to
/// the next backup, then the server hands the next station; Sandy talking ducks it; the sleep
/// timer and the quiet limit end it; the robot taking it stops the phone; a stale command is
/// ignored; and the bar's line and switch.
@MainActor
final class RadioPlayerTests: XCTestCase {
    private final class Engine: RadioEngine {
        var volume: Float = 1
        var onDead: (() -> Void)?
        var played: [URL] = []
        var stopped = 0
        func play(_ url: URL) { played.append(url) }
        func stop() { stopped += 1 }
    }

    private final class Server: RadioServer {
        var dead: [String] = []
        var next: RadioCommand?
        var now: RadioCommand?
        func radioNow() async throws -> RadioCommand? { now }
        func radioDead(uuid: String) async throws -> RadioOutcome {
            dead.append(uuid)
            let radio = try next.map { cmd -> String in
                let data = try JSONSerialization.data(withJSONObject: [
                    "action": cmd.action, "where": cmd.place, "rev": cmd.rev, "gain": cmd.gain,
                    "station": ["uuid": cmd.station?.uuid ?? "", "name": cmd.station?.name ?? "",
                                "url": cmd.station?.url ?? "", "backups": cmd.station?.backups ?? []]])
                return String(bytes: data, encoding: .utf8) ?? ""
            }
            let json = #"{"ok": true, "reply": "", "radio": \#(radio ?? "null")}"#
            return try JSONDecoder().decode(RadioOutcome.self, from: Data(json.utf8))
        }
    }

    private var clock = Date(timeIntervalSince1970: 1_800_000_000)
    private let fairuz = RadioStation(uuid: "u1", name: "فيروز", url: "https://a.example/fm",
                                      backups: ["https://b.example/fm"])
    private let news = RadioStation(uuid: "u2", name: "BBC", url: "https://c.example/fm")

    private struct Rig {
        let player: RadioPlayer
        let engine: Engine
        let server: Server
    }

    private func make() -> Rig {
        let engine = Engine(), server = Server()
        let player = RadioPlayer(engine: engine, now: { [unowned self] in self.clock }, ticks: false)
        player.server = server
        return Rig(player: player, engine: engine, server: server)
    }

    override func tearDown() {
        NoticeCenter.shared.drop()
        super.tearDown()
    }

    func testAPlayCommandPlaysItsStationAtItsGain() {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz, gain: 60))
        XCTAssertEqual(player.station, fairuz)
        XCTAssertEqual(engine.played.map(\.absoluteString), ["https://a.example/fm"])
        XCTAssertEqual(engine.volume, 0.6, accuracy: 0.001)
        player.apply(RadioCommand(action: "gain", rev: 2, station: fairuz, gain: 80))
        XCTAssertEqual(engine.volume, 0.8, accuracy: 0.001)
        XCTAssertEqual(engine.played.count, 1, "a gain does not start it again")
        player.apply(RadioCommand(action: "stop", rev: 3))
        XCTAssertNil(player.station)
    }

    func testAnOlderCommandIsIgnored() {
        let rig = make()
        let player = rig.player
        player.apply(RadioCommand(action: "play", rev: 5, station: fairuz))
        player.apply(RadioCommand(action: "stop", rev: 4))
        XCTAssertEqual(player.station, fairuz)
    }

    func testTheRobotTakingItStopsThePhone() {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz))
        player.apply(RadioCommand(action: "play", place: "robot", rev: 2, station: news))
        XCTAssertNil(player.station)
        XCTAssertEqual(engine.played.count, 1)
    }

    func testHttpAndHttpsLinksArePlayedAndNoOtherScheme() {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1,
                                  station: RadioStation(uuid: "x", name: "x", url: "file:///etc/fm",
                                                        backups: ["ftp://plain.example/fm"])))
        XCTAssertNil(player.station)
        XCTAssertTrue(engine.played.isEmpty)
        player.apply(RadioCommand(action: "play", rev: 2,
                                  station: RadioStation(uuid: "y", name: "y", url: "http://plain.example/fm")))
        XCTAssertEqual(engine.played.map(\.absoluteString), ["http://plain.example/fm"])
    }

    func testADeadLinkTakesTheBackupThenTheServersNextStation() async throws {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        let server = rig.server
        server.next = RadioCommand(action: "next", rev: 2, station: news)
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz))
        engine.onDead?()
        XCTAssertEqual(engine.played.last?.absoluteString, "https://b.example/fm")
        XCTAssertEqual(NoticeCenter.shared.notice?.text, L10nRadio.s("switched"))
        engine.onDead?()
        for _ in 0..<50 where player.station != news { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(server.dead, ["u1"])
        XCTAssertEqual(player.station, news)
        XCTAssertEqual(engine.played.last?.absoluteString, "https://c.example/fm")
    }

    func testAllDeadWithNoNextStopsIt() async throws {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        let server = rig.server
        player.apply(RadioCommand(action: "play", rev: 1, station: news))
        engine.onDead?()
        for _ in 0..<50 where player.station != nil { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(server.dead, ["u2"])
        XCTAssertNil(player.station)
    }

    func testSandyTalkingDucksItAndItComesBack() {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz, gain: 100))
        player.duck("call", true)
        XCTAssertEqual(engine.volume, RadioPlayer.duckLevel, accuracy: 0.001)
        player.duck("speech", true)
        player.duck("call", false)
        XCTAssertEqual(engine.volume, RadioPlayer.duckLevel, accuracy: 0.001, "still reading a reply")
        player.duck("speech", false)
        XCTAssertEqual(engine.volume, 1, accuracy: 0.001)
    }

    func testTheQuietLimitStopsItAndATurnResetsIt() {
        let rig = make()
        let player = rig.player
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz))
        clock += RadioPlayer.quietLimit - 60
        player.heard()
        clock += RadioPlayer.quietLimit - 60
        player.tick()
        XCTAssertNotNil(player.station)
        clock += 120
        player.tick()
        XCTAssertNil(player.station)
    }

    func testTheSleepTimerFadesItOut() async throws {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz, gain: 100,
                                  stopAt: clock.addingTimeInterval(60)))
        XCTAssertNotNil(player.stopAt)
        clock += 61
        player.tick()
        try await Task.sleep(for: .seconds(RadioPlayer.sleepFade + 1))
        XCTAssertNil(player.station)
        XCTAssertGreaterThan(engine.stopped, 0)
    }

    func testAPollThatFindsNothingPlayingStopsIt() async {
        let rig = make()
        let player = rig.player
        let server = rig.server
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz))
        server.now = nil
        await player.poll()
        XCTAssertNil(player.station)
    }

    func testTheReplysRadioIsReadAndTheBarNeedsItsSwitch() throws {
        let cmd = RadioCommand.from(["type": "radio", "action": "play", "where": "phone", "rev": 3, "gain": 50,
                                     "station": ["uuid": "u1", "name": "فيروز", "url": "https://a.example/fm",
                                                 "backups": []],
                                     "stop_at": "2026-12-09T22:30:00.123456+00:00"])
        XCTAssertEqual(cmd?.station?.uuid, "u1")
        XCTAssertNotNil(cmd?.stopAt)
        XCTAssertTrue(RadioAccess.shows(on: ["radio"]))
        XCTAssertFalse(RadioAccess.shows(on: ["hub"]))
        let line = RadioBar.sleepLine(until: clock.addingTimeInterval(24 * 60 + 5), now: clock)
        XCTAssertTrue(line.contains("25") || line.contains("٢٥"), line)
    }

    /// I1-04: after a phone call it stayed silent with the bar saying it plays.
    func testItPlaysAgainAfterAPhoneCallOrSaysItIsOff() {
        let rig = make()
        let player = rig.player
        let engine = rig.engine
        player.apply(RadioCommand(action: "play", rev: 1, station: fairuz, gain: 60))
        player.interrupted(true)
        XCTAssertEqual(engine.played.count, 1)
        player.interrupted(false, resume: true)
        XCTAssertEqual(engine.played.map(\.absoluteString), ["https://a.example/fm", "https://a.example/fm"])
        XCTAssertEqual(player.station, fairuz)
        player.interrupted(false)
        XCTAssertEqual(engine.played.count, 2, "nothing was interrupted: it is not started over")
        player.interrupted(true)
        player.interrupted(false, resume: false)
        XCTAssertNil(player.station)
    }

    /// Final audit: stopped while the server was looking for another station, it played that one.
    func testStoppedWhileTheNextStationIsLookedForItStaysOff() async throws {
        let rig = make()
        rig.server.next = RadioCommand(action: "next", rev: 2, station: fairuz)
        rig.player.apply(RadioCommand(action: "play", rev: 1, station: news))
        rig.engine.onDead?()   // its only link
        rig.player.stop()
        for _ in 0..<50 where rig.server.dead.isEmpty { try await Task.sleep(for: .milliseconds(10)) }
        try await Task.sleep(for: .milliseconds(100))
        XCTAssertNil(rig.player.station, "a station he stopped came back as another")
        XCTAssertEqual(rig.engine.played.count, 1)
    }
}
