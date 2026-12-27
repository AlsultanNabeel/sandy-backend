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
        case .thunder: return "cloud.bolt.rain.fill"
        case .snow: return "cloud.snow.fill"
        case .rain: return "cloud.rain.fill"
        case .fog: return "cloud.fog.fill"
        case .partly: return "cloud.sun.fill"
        case .cloudy: return "cloud.fill"
        case .clear: return "sun.max.fill"
        }
    }

    static func symbol(for description: String) -> String {
        WeatherSky(description)?.symbol ?? "cloud.sun.fill"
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

/// شاشة الطقس الكاملة — لقطة كبيرة + تفاصيل (شعور/رطوبة/عظمى/صغرى/غروب) +
/// حقل لتغيير المدينة (يُحفظ آخرها). الجلب عبر ستور يملكه العرض.
struct WeatherView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @StateObject private var store = WeatherStore()
    @State private var cityAsk: BubbleAsk?

    var body: some View {
        // الخلفية موحّدة على مستوى MainTabView — لا نكرّرها هون (طبقة مهدورة).
        ZStack {
            VStack(spacing: 0) {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                        .padding(.horizontal, Theme.Spacing.md)
                        .padding(.top, Theme.Spacing.sm)
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                content
            }
        }
        .navigationTitle(lang.s("weather.title"))
        .toolbar {
            ToolbarItem(placement: .navigationBarTrailing) {
                SandyButton(title: lang.s("weather.change"),
                            systemImage: "mappin.and.ellipse",
                            style: .secondary) {
                    store.notice = ""
                    cityAsk = BubbleAsk(id: "city")
                }
            }
        }
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.85).reduced, value: store.snapshot?.city)
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .bubble(item: $cityAsk) { _, close in
            RenameCard(heading: lang.s("weather.change"), placeholder: lang.s("weather.cityPlaceholder"),
                       current: store.city, dismiss: close) { newCity in
                Task { await store.setCity(newCity, api: state.api) }
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        if let snap = store.snapshot {
            ScrollView {
                VStack(spacing: Theme.Spacing.lg) {
                    if store.offline { OfflineBanner() }
                    Text(lang.s("weather.intro"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .frame(maxWidth: .infinity, alignment: .leading)

                    heroCard(snap)
                    detailsGrid(snap)
                    if let ahead = snap.ahead, !ahead.isEmpty { aheadCard(ahead) }
                }
                .padding(Theme.Spacing.md)
                .padding(.bottom, Theme.Spacing.section)
            }
        } else if store.loading {
            VStack(spacing: Theme.Spacing.md) {
                SkeletonBlock(cornerRadius: Theme.Radius.card).frame(height: 180)
                SkeletonBlock(cornerRadius: Theme.Radius.card).frame(height: 90)
            }
            .padding(Theme.Spacing.md)
            .frame(maxHeight: .infinity, alignment: .top)
        } else {
            emptyView
        }
    }

    private func heroCard(_ snap: WeatherSnapshot) -> some View {
        VStack(spacing: Theme.Spacing.sm) {
            Image(systemName: WeatherSky.symbol(for: snap.description))
                .scaledFont(Theme.Icon.xl + 24, relativeTo: .largeTitle)
                .symbolRenderingMode(.multicolor)
                .foregroundColor(Theme.Colors.accent)
            Text(snap.tempDisplay)
                .scaledFont(56, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                .foregroundColor(Theme.Colors.primaryText)
            Text(WeatherSky.text(snap.description, in: lang.lang))
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
                .multilineTextAlignment(.center)
            HStack(spacing: Theme.Spacing.xs) {
                Image(systemName: "mappin.circle.fill")
                    .font(Theme.Typography.caption)
                Text(snap.city)
                    .font(Theme.Typography.callout)
            }
            .foregroundColor(Theme.Colors.secondaryText)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.sm)
        .sandyCard(.primary)
    }

    private func detailsGrid(_ snap: WeatherSnapshot) -> some View {
        let cols = [GridItem(.flexible(), spacing: Theme.Spacing.md),
                    GridItem(.flexible(), spacing: Theme.Spacing.md)]
        return LazyVGrid(columns: cols, spacing: Theme.Spacing.md) {
            detailCell(icon: "thermometer.medium", title: lang.s("weather.feelsLike"),
                       value: "\(snap.feelsLikeC)°")
            detailCell(icon: "humidity.fill", title: lang.s("weather.humidity"),
                       value: "\(snap.humidity)%")
            detailCell(icon: "arrow.up", title: lang.s("weather.high"),
                       value: "\(snap.maxTempC)°")
            detailCell(icon: "arrow.down", title: lang.s("weather.low"),
                       value: "\(snap.minTempC)°")
            if !snap.sunset.isEmpty {
                detailCell(icon: "sunset.fill", title: lang.s("weather.sunset"),
                           value: snap.sunset(in: lang.lang))
            }
        }
    }

    /// Tomorrow and the day after, a line each.
    private func aheadCard(_ days: [WeatherDay]) -> some View {
        VStack(spacing: Theme.Spacing.md) {
            ForEach(Array(days.prefix(2).enumerated()), id: \.offset) { n, day in
                HStack(spacing: Theme.Spacing.md) {
                    Image(systemName: WeatherSky.symbol(for: day.description))
                        .scaledFont(Theme.Icon.md, weight: .semibold)
                        .symbolRenderingMode(.multicolor)
                        .frame(width: Theme.Icon.lg)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(lang.s(n == 0 ? "weather.tomorrow" : "weather.dayAfter"))
                            .font(Theme.Typography.headline)
                            .foregroundColor(Theme.Colors.primaryText)
                        Text(WeatherSky.text(day.description, in: lang.lang))
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.secondaryText)
                        if day.rain > 0 {
                            Text(String(format: lang.s("weather.rainChance"), AppLocale.number(day.rain)))
                                .font(Theme.Typography.caption)
                                .foregroundColor(Theme.Colors.tertiaryText)
                        }
                    }
                    Spacer(minLength: 0)
                    Text(verbatim: "\(day.maxTempC)° / \(day.minTempC)°")
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.primaryText)
                        .environment(\.layoutDirection, .leftToRight)
                }
                .accessibilityElement(children: .combine)
            }
        }
        .sandyCard(.info)
    }

    private func detailCell(icon: String, title: String, value: String) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.secondary)
                .frame(width: Theme.Icon.lg)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(title)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                Text(value)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
            }
            Spacer(minLength: 0)
        }
        .sandyCard(.info)
    }

    private var emptyView: some View {
        VStack(spacing: Theme.Spacing.md) {
            Image(systemName: "cloud.sun.fill")
                .scaledFont(Theme.Icon.xl, relativeTo: .largeTitle)
                .foregroundColor(Theme.Colors.secondaryText)
            Text(lang.s("weather.empty"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .multilineTextAlignment(.center)
            SandyButton(title: lang.s("weather.change"),
                        systemImage: "mappin.and.ellipse") {
                store.notice = ""
                cityAsk = BubbleAsk(id: "city")
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(.horizontal, Theme.Spacing.lg)
    }
}
