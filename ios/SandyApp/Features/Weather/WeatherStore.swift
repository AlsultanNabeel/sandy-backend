import SwiftUI

@MainActor
final class WeatherStore: LoadableStore {
    @Published var snapshot: WeatherSnapshot?
    @Published var city: String

    /// مفتاح حفظ آخر مدينة — تُسترجع تلقائيًا عند الإقلاع.
    private static let cityKey = "sandy_weather_city"

    private var loadTask: Task<Void, Never>?

    override init() {
        city = UserDefaults.standard.string(forKey: Self.cityKey) ?? ""
    }

    /// جلب الطقس للمدينة الحالية بمهمة يملكها الستور (تُلغى عند إعادة الطلب).
    func load(api: APIClient) async {
        // Another screen's store may have picked a city since: the saved one is the truth.
        city = UserDefaults.standard.string(forKey: Self.cityKey) ?? city
        loadTask?.cancel()
        restoreSnapshot(WeatherSnapshot.self, key: "weather", api: api) { snapshot = $0 }
        let gen = beginLoad()
        let task = Task { @MainActor in
            defer { endLoad(gen) }
            do {
                let r = try await api.weatherNow(city: city)
                guard isCurrentLoad(gen) else { return }
                snapshot = r
                clearNotice()
                markLoaded()
                saveSnapshot(r, key: "weather", api: api)
            } catch {
                failLoad(error, generation: gen) { notify("weather.errorLoad") }
            }
        }
        loadTask = task
        await task.value
    }

    /// غيّر المدينة، احفظها، وأعد الجلب.
    func setCity(_ newCity: String, api: APIClient) async {
        let trimmed = newCity.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed != city {
            // The old city's weather never stands under the new one, on the screen or on disk.
            snapshot = nil
            hasSnapshot = false
            saveSnapshot(WeatherSnapshot?.none, key: "weather", api: api)
        }
        city = trimmed
        UserDefaults.standard.set(trimmed, forKey: Self.cityKey)
        await load(api: api)
    }
}
