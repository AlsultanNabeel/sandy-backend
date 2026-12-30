import SwiftUI

// ─────────────────────────────────────────────────────────────────────────
//  Weather — شاشة الطقس (من الملف الشخصي). اليوم بيعرض الحرارة بس، بالزاوية.
//
//  المصدر: GET /api/weather?city=<اسم المدينة> — غلاف رفيع حول نفس مُحرّك
//  الطقس اللي تستعمله ساندي بالشات. الموقع = نص حر للمدينة يكتبه المستخدم،
//  بنحفظ آخر مدينة بالـ UserDefaults حتى ترجع نفسها كل مرة. الباك-إند يرجّع
//  لقطة اليوم (الحالة الحالية + عظمى/صغرى اليوم + الغروب) وتوقّع يومين بعده.
//
//  نمط الستور المعتمد: الجلب بمهمة يملكها الستور.
// ─────────────────────────────────────────────────────────────────────────

// MARK: - النموذج

/// لقطة طقس — تطابق مفاتيح GET /api/weather. wttr.in يرجّع الأرقام كنصوص،
/// فنخزّنها نصوصًا ونعرضها كما هي (مع رمز الدرجة عند العرض).
struct WeatherSnapshot: Codable {
    let city: String
    let description: String
    let tempC: String
    let feelsLikeC: String
    let humidity: String
    let maxTempC: String
    let minTempC: String
    let sunset: String
    /// Tomorrow, then the day after; none in a snapshot kept before they were read.
    var ahead: [WeatherDay]?
}

/// One day ahead: its midday sky, its high and low, and its likeliest rain (percent).
struct WeatherDay: Codable, Hashable {
    let description: String
    let maxTempC: String
    let minTempC: String
    let rain: Int
}

/// What the sky is, read from the source's words (wttr.in's, English): its picture, and its name
/// in Arabic.
enum WeatherSky: String, CaseIterable {
    case thunder, snow, rain, fog, partly, cloudy, clear

    private static let words: [(WeatherSky, [String])] = [
        (.thunder, ["thunder", "رعد", "عاصف"]),
        (.snow, ["snow", "ثلج", "sleet", "ice pellets", "blizzard"]),
        (.rain, ["rain", "drizzle", "مطر", "shower"]),
        (.fog, ["fog", "mist", "ضباب", "haze"]),
        (.partly, ["partly", "جزئي"]),
        (.cloudy, ["overcast", "cloud", "غيوم", "غائم"]),
        (.clear, ["clear", "sunny", "صافي", "مشمس", "شمس"]),
    ]

    init?(_ description: String) {
        let said = description.lowercased()
        guard let sky = Self.words.first(where: { $0.1.contains { said.contains($0) } })?.0 else { return nil }
        self = sky
    }

    var symbol: String {
        switch self {
        case .thunder: return "cloud.bolt.rain"
        case .snow: return "cloud.snow"
        case .rain: return "cloud.rain"
        case .fog: return "cloud.fog"
        case .partly: return "cloud.sun"
        case .cloudy: return "cloud"
        case .clear: return "sun.max"
        }
    }

    /// How she stands in such weather.
    var mood: String {
        switch self {
        case .thunder: return "worried"
        case .clear, .partly: return "happy"
        case .snow, .rain, .fog, .cloudy: return "calm"
        }
    }

    static func symbol(for description: String) -> String {
        WeatherSky(description)?.symbol ?? "cloud.sun"
    }

    /// The sky in the app's language: the source's own words in English, ours in Arabic.
    static func text(_ description: String, in lang: AppLang) -> String {
        guard lang == .ar, let sky = WeatherSky(description) else { return description }
        return translate(lang, "weather.sky.\(sky.rawValue)")
    }
}

extension WeatherSnapshot {
    /// The sunset as the source writes it («04:39 PM»), with the app's own word for the half.
    func sunset(in lang: AppLang) -> String {
        guard lang == .ar else { return sunset }
        return sunset.replacingOccurrences(of: "AM", with: "ص").replacingOccurrences(of: "PM", with: "م")
    }

    /// درجة الحرارة الحالية مع رمز الدرجة (مثلاً "24°").
    var tempDisplay: String { "\(tempC)°" }
}

// MARK: - الشاشة الكاملة

/// شاشة الطقس الكاملة — الحرارة رقم الشاشة الواحد، وتحتها التفاصيل ويومين قدّام، وتغيير المدينة
/// (يُحفظ آخرها). الجلب عبر ستور يملكه العرض.
struct WeatherView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @StateObject private var store = WeatherStore()
    @State private var cityAsk: Ask?

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.xl) {
                if let snap = store.snapshot {
                    today(snap)
                } else if store.loading {
                    LoadingDots().frame(maxWidth: .infinity).padding(.vertical, Theme.Spacing.xxl)
                } else {
                    EmptyStage(line: lang.s("weather.empty"), mood: "curious")
                }
                Group {
                    if store.offline { OfflineBanner() }
                    if !store.notice.isEmpty { SandyNotice(store.notice, kind: .gentleWarning) }
                    Button(lang.s("weather.change")) {
                        store.notice = ""
                        cityAsk = Ask(id: "city")
                    }
                    .buttonStyle(store.snapshot == nil ? .sandyMain : .sandyLink)
                }
                .padding(.horizontal, Theme.Spacing.lg)
            }
            .padding(.bottom, Theme.Spacing.xl)
        }
        .background(SandyBackground())
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
        .animation(Animation.sandy.reduced, value: store.snapshot?.city)
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .smallSheet(item: $cityAsk) { _, close in
            RenameCard(heading: lang.s("weather.change"), placeholder: lang.s("weather.cityPlaceholder"),
                       current: store.city, dismiss: close) { newCity in
                Task { await store.setCity(newCity, api: state.api) }
            }
        }
    }

    @ViewBuilder
    private func today(_ snap: WeatherSnapshot) -> some View {
        VStack(spacing: Theme.Spacing.lg) {
            SandyScene(mood: WeatherSky(snap.description)?.mood ?? "idle", height: 280)
            StageWords(caption: snap.city, title: snap.tempDisplay, isNumber: true,
                       line: WeatherSky.text(snap.description, in: lang.lang))
        }
        VStack(spacing: Theme.Spacing.sm) {
            row("thermometer.medium", "weather.feelsLike", "\(snap.feelsLikeC)°")
            row("arrow.up.arrow.down", "weather.highLow", "\(snap.maxTempC)° / \(snap.minTempC)°")
            row("humidity", "weather.humidity", "\(snap.humidity)%")
            if !snap.sunset.isEmpty { row("sunset", "weather.sunset", snap.sunset(in: lang.lang)) }
        }
        .padding(.horizontal, Theme.Spacing.lg)
        if let ahead = snap.ahead, !ahead.isEmpty {
            VStack(spacing: Theme.Spacing.sm) {
                ForEach(Array(ahead.prefix(2).enumerated()), id: \.offset) { n, day in
                    SandyRow(icon: WeatherSky.symbol(for: day.description),
                             title: lang.s(n == 0 ? "weather.tomorrow" : "weather.dayAfter"),
                             detail: said(day), value: "\(day.maxTempC)° / \(day.minTempC)°")
                        .accessibilityElement(children: .combine)
                }
            }
            .padding(.horizontal, Theme.Spacing.lg)
        }
    }

    /// The sky of a day ahead, and its rain when there may be some.
    private func said(_ day: WeatherDay) -> String {
        let sky = WeatherSky.text(day.description, in: lang.lang)
        guard day.rain > 0 else { return sky }
        return sky + " · " + String(format: lang.s("weather.rainChance"), AppLocale.number(day.rain))
    }

    private func row(_ icon: String, _ titleKey: String, _ value: String) -> some View {
        SandyRow(icon: icon, title: lang.s(titleKey), value: value).accessibilityElement(children: .combine)
    }
}
