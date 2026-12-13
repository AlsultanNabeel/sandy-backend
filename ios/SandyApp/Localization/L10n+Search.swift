import Foundation

// Namespace: search — the Search tab. External web research (Exa) + place search
// (Google Places) over GET /api/research, shown as structured results.
enum L10nSearch {
    static let ns = "search"

    static let table = L10nTable(
        ar: [
            "placeholder":  .text("دوّر عن أي إشي…"),
            "kind.web":     .text("الويب"),
            "kind.places":  .text("أماكن"),
            "hint":         .text("اكتب واطلب، وبدوّرلك على الويب وعالأماكن وبجيبلك النتائج."),
            "empty":        .text("ما لقيت نتائج. جرّب كلمات تانية."),
            "error":        .text("ما قدرت أكمّل البحث. جرّب كمان مرة."),
            "places.map":   .text("الخريطة"),
            "places.call":  .text("اتصال"),
            "places.site":  .text("الموقع"),
        ],
        en: [
            "placeholder":  .text("Search anything…"),
            "kind.web":     .text("Web"),
            "kind.places":  .text("Places"),
            "hint":         .text("Type and ask. I'll look across the web and places and bring back results."),
            "empty":        .text("No results. Try different words."),
            "error":        .text("Couldn't complete the search. Try again."),
            "places.map":   .text("Map"),
            "places.call":  .text("Call"),
            "places.site":  .text("Website"),
        ]
    )
}
