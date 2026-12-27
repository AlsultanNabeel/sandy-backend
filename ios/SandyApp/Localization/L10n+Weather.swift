import Foundation

// Namespace: weather — the Weather screen + the embeddable Home card. Live
// current conditions for a city over GET /api/weather. Sandy's warm voice;
// male user → masculine forms.
enum L10nWeather {
    static let ns = "weather"

    static let table = L10nTable(
        ar: [
            "title":          .text("الطقس"),
            "intro":          .text("شوف حالة الجو بمدينتك، وغيّر المدينة وقت ما بدك."),
            "cityPlaceholder": .text("اكتب اسم مدينتك…"),
            "change":         .text("غيّر المدينة"),
            "feelsLike":      .text("الشعور الفعلي"),
            "humidity":       .text("الرطوبة"),
            "high":           .text("العظمى"),
            "low":            .text("الصغرى"),
            "sunset":         .text("الغروب"),
            "tomorrow": .text("بكرا"),
            "dayAfter": .text("بعد بكرا"),
            "rainChance": .text("احتمال المطر %@٪"),
            "sky.thunder": .text("عاصفة رعدية"),
            "sky.snow": .text("ثلج"),
            "sky.rain": .text("مطر"),
            "sky.fog": .text("ضباب"),
            "sky.partly": .text("غيوم متفرقة"),
            "sky.cloudy": .text("غيوم"),
            "sky.clear": .text("صافي"),
            "empty":          .text("اكتب اسم مدينة وبجيبلك حالة الجو فيها."),
            "errorLoad":      .text("ما قدرت أجيب الطقس. جرّب كمان مرة."),
        ],
        en: [
            "title":          .text("Weather"),
            "intro":          .text("Check the weather in your city, and change the city whenever you like."),
            "cityPlaceholder": .text("Type your city…"),
            "change":         .text("Change city"),
            "feelsLike":      .text("Feels like"),
            "humidity":       .text("Humidity"),
            "high":           .text("High"),
            "low":            .text("Low"),
            "sunset":         .text("Sunset"),
            "tomorrow": .text("Tomorrow"),
            "dayAfter": .text("The day after"),
            "rainChance": .text("%@%% chance of rain"),
            "sky.thunder": .text("Thunderstorm"),
            "sky.snow": .text("Snow"),
            "sky.rain": .text("Rain"),
            "sky.fog": .text("Fog"),
            "sky.partly": .text("Partly cloudy"),
            "sky.cloudy": .text("Cloudy"),
            "sky.clear": .text("Clear"),
            "empty":          .text("Type a city and I'll bring you its weather."),
            "errorLoad":      .text("Couldn't load the weather. Try again."),
        ]
    )
}
