import Combine
import XCTest
@testable import SandyApp

/// Pull to refresh (13 Dec): the system's spinner is the only sign. A load begun by a pull
/// does not raise `loading` (it swapped the empty state for a spinner under his finger and
/// the screen jumped), and a notice on screen stays until the answer is in.
@MainActor
final class PullToRefreshTests: XCTestCase {
    private var bag: Set<AnyCancellable> = []

    override func tearDown() {
        StubNetwork.uninstall()
        bag.removeAll()
        super.tearDown()
    }

    private func loadingSeen(_ store: LoadableStore) -> () -> [Bool] {
        var seen: [Bool] = []
        store.$loading.dropFirst().sink { seen.append($0) }.store(in: &bag)
        return { seen }
    }

    func testAPulledLoadNeverRaisesLoading() async {
        let api = TestClient.make()
        let store = RulesStore()
        let seen = loadingSeen(store)
        StubNetwork.install(json: #"{"rules": [], "max": 20}"#)
        await LoadableStore.pulled { await store.load(api: api) }
        XCTAssertEqual(seen(), [], "a pull flipped loading and swapped what the screen shows")
        XCTAssertFalse(store.loading)
        await store.load(api: api)
        XCTAssertEqual(seen(), [true, false], "a load that is not a pull lost its spinner")
    }

    func testANoticeStaysUntilThePullEnds() async {
        let api = TestClient.make()
        let store = RulesStore()
        store.notice = "old"
        StubNetwork.install(json: #"{"rules": [], "max": 20}"#)
        await LoadableStore.pulled {
            await store.load(api: api)
            XCTAssertEqual(store.notice, "old", "the notice went at the start of the pull")
        }
        XCTAssertEqual(store.notice, "", "a pull that worked kept the old notice")
    }

    func testAPullThatFailsKeepsItsNotice() async {
        let api = TestClient.make()
        let store = RulesStore()
        StubNetwork.install(status: 500, json: #"{"error": "x"}"#)
        await store.load(api: api)
        let failed = store.notice
        XCTAssertFalse(failed.isEmpty)
        await LoadableStore.pulled { await store.load(api: api) }
        XCTAssertEqual(store.notice, failed, "a pull that failed again lost its notice")
    }

    /// My Life's numbers and project lists landing mid-pull re-laid the header under his
    /// finger: they wait for the pull to end.
    func testWhatLandsMidPullWaitsForTheEnd() async {
        var applied = false
        await LoadableStore.pulled {
            LoadableStore.whenNotPulling { applied = true }
            XCTAssertFalse(applied, "a change was put on screen during the pull")
        }
        XCTAssertTrue(applied, "a change held by a pull never came")
        var now = false
        LoadableStore.whenNotPulling { now = true }
        XCTAssertTrue(now, "outside a pull a change waited")
    }
}
