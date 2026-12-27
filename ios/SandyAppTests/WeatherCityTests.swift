import XCTest
@testable import SandyApp

/// Today and Profile › Weather each hold a weather store. A city picked in Profile used to
/// stay unseen by Today, which then saved its old city's weather over the new one.
@MainActor
final class WeatherCityTests: XCTestCase {
    private let key = "sandy_weather_city"
    private var saved: String?

    override func setUp() { saved = UserDefaults.standard.string(forKey: key) }

    override func tearDown() {
        UserDefaults.standard.set(saved, forKey: key)
        StubNetwork.uninstall()
    }

    /// I3-30: with no network the old city's weather stayed under the new one with no word.
    func testAnotherCityWithNoNetworkDoesNotShowTheOldOnes() async {
        UserDefaults.standard.set("Cairo", forKey: key)
        let api = TestClient.make()
        let store = WeatherStore()
        StubNetwork.install(json: #"{"city":"Cairo","description":"صافي","temp_c":"20"}"#)
        await store.load(api: api)
        XCTAssertNotNil(store.snapshot)
        StubNetwork.install(status: StubNetwork.offline, json: "{}")
        await store.setCity("Amman", api: api)
        XCTAssertNil(store.snapshot)
        XCTAssertFalse(store.notice.isEmpty)
    }

    func testACityPickedElsewhereIsTheOneLoaded() async throws {
        UserDefaults.standard.set("Cairo", forKey: key)
        let today = WeatherStore()
        StubNetwork.install(json: #"{"city":"Amman","description":"صافي","temp_c":"20"}"#)
        let api = TestClient.make()
        await WeatherStore().setCity("Amman", api: api)      // Profile › Weather
        await today.load(api: api)
        let last = try XCTUnwrap(StubNetwork.requests.last?.url?.absoluteString)
        XCTAssertTrue(last.hasSuffix("city=Amman"), last)
        XCTAssertEqual(today.city, "Amman")
    }

    func testTheSkyIsSaidInTheAppsLanguage() {
        XCTAssertEqual(WeatherSky.text("Partly cloudy", in: .ar), "غيوم متفرقة")
        XCTAssertEqual(WeatherSky.text("Patchy rain nearby", in: .ar), "مطر")
        XCTAssertEqual(WeatherSky.text("Partly cloudy", in: .en), "Partly cloudy")
        XCTAssertEqual(WeatherSky.symbol(for: "Partly cloudy"), "cloud.sun.fill")
        for sky in WeatherSky.allCases {
            XCTAssertFalse(translate(.ar, "weather.sky.\(sky.rawValue)").contains("weather."), sky.rawValue)
        }
    }

    func testTheDaysAheadAreRead() async throws {
        StubNetwork.install(json: #"{"city": "غزة", "description": "Sunny", "temp_c": "20", "sunset": "04:39 PM", "# +
            #""ahead": [{"description": "Light rain", "max_temp_c": "18", "min_temp_c": "11", "rain": 70}]}"#)
        let now = try await TestClient.make().weatherNow(city: "غزة")
        XCTAssertEqual(now.ahead, [WeatherDay(description: "Light rain", maxTempC: "18", minTempC: "11", rain: 70)])
        XCTAssertEqual(now.sunset(in: .ar), "04:39 م")
    }
}
