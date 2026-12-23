import XCTest
@testable import SandyApp

/// Groups in the album: photos that belong together with their story, made and changed by
/// hand, and the grid showing one group's photos.
@MainActor
final class PhotoGroupTests: XCTestCase {
    override func tearDown() { StubNetwork.uninstall() }

    private static let group = #"{"id":"g1","title":"مؤتمر عمّان","kind":"مناسبة","story":"","people":["سامي","# +
        #""ليلى"],"place":"عمّان","date":"","count":2,"cover":"p1"}"#

    private func answers(_ request: URLRequest) -> (Int, Data) {
        let url = request.url?.absoluteString ?? ""
        if request.httpMethod == "POST" || request.httpMethod == "PATCH" {
            return (200, Data(#"{"item":\#(Self.group)}"#.utf8))
        }
        if url.contains("/groups") { return (200, Data(#"{"items":[\#(Self.group)]}"#.utf8)) }
        if url.contains("/albums") { return (200, Data(#"{"items":[]}"#.utf8)) }
        return (200, Data((#"{"items":[{"id":"p1","name":"","caption":"","tags":[],"groups":["g1"],"# +
            #""created_at":""}]}"#).utf8))
    }

    private func body(_ method: String) throws -> [String: Any] {
        let request = try XCTUnwrap(StubNetwork.requests.first { $0.httpMethod == method })
        return try XCTUnwrap(JSONSerialization.jsonObject(with: StubNetwork.body(of: request)) as? [String: Any])
    }

    func testANewGroupIsSentWithItsPhotosAndStory() async throws {
        StubNetwork.install(answers)
        let store = PhotosStore()
        let fields = PhotoGroupFields(title: "مؤتمر عمّان", kind: "مناسبة", story: "قابلت ٣ أشخاص",
                                      people: ["سامي", "ليلى"], place: "عمّان", date: "")
        let error = await store.saveGroup(api: TestClient.make(), id: nil, fields: fields,
                                          add: ["p1", "p2"], remove: [])
        XCTAssertNil(error)
        let sent = try body("POST")
        XCTAssertEqual(sent["title"] as? String, "مؤتمر عمّان")
        XCTAssertEqual(sent["story"] as? String, "قابلت ٣ أشخاص")
        XCTAssertEqual(sent["people"] as? [String], ["سامي", "ليلى"])
        XCTAssertEqual(sent["photo_ids"] as? [String], ["p1", "p2"])
        XCTAssertEqual(store.groups.map(\.id), ["g1"])
        XCTAssertEqual(store.groupTitles(of: store.photos[0]), ["مؤتمر عمّان"])
    }

    func testAChangedGroupSendsOnlyThePhotosInAndOut() async throws {
        StubNetwork.install(answers)
        let store = PhotosStore()
        _ = await store.saveGroup(api: TestClient.make(), id: "g1",
                                  fields: PhotoGroupFields(title: "مؤتمر عمّان"),
                                  add: ["p3"], remove: ["p2"])
        let sent = try body("PATCH")
        XCTAssertEqual(sent["add"] as? [String], ["p3"])
        XCTAssertEqual(sent["remove"] as? [String], ["p2"])
        XCTAssertNil(sent["photo_ids"])
    }

    func testPickingAGroupShowsItsPhotos() async {
        StubNetwork.install(answers)
        let store = PhotosStore()
        let api = TestClient.make()
        store.selectedAlbum = "سفر"
        store.select(group: "g1", api: api)
        XCTAssertNil(store.selectedAlbum)
        // Picking loads by itself; a second load asked for here would race it.
        for _ in 0..<60 where store.shownGroup == nil { try? await Task.sleep(nanoseconds: 50_000_000) }
        let asked = StubNetwork.requests.compactMap { $0.url?.absoluteString }
        XCTAssertTrue(asked.contains { $0.contains("group=g1") }, asked.joined(separator: "\n"))
        XCTAssertEqual(store.shownGroup?.title, "مؤتمر عمّان")
    }

    func testPeopleAreSplitOnEitherComma() {
        XCTAssertEqual(PhotoGroupSheet.names("سامي، ليلى, Omar\n"), ["سامي", "ليلى", "Omar"])
    }
}
