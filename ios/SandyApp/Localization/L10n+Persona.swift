import Foundation

// Namespace: persona — per-user personality customization (dialect + custom
// instructions). Tucked in the Profile archive: an advanced/opt-in place. Her
// Palestinian identity is NOT editable here — it's locked server-side.
enum L10nPersona {
    static let ns = "persona"

    static let table = L10nTable(
        ar: [
            "title":              .text("شخصية ساندي"),
            "intro":              .text("لو ما غيّرت شي هون، بتضل ساندي بشخصيتها اللطيفة الافتراضية. هويتها الفلسطينية ثابتة دايماً ومش قابلة للتغيير."),
            "dialectLabel":       .text("اللهجة"),
            "lengthLabel":        .text("طول ردودها"),
            "lengthAuto":         .text("على قد السؤال"),
            "lengthShort":        .text("قصير"),
            "lengthNormal":       .text("وسط"),
            "lengthLong":         .text("طويل"),
            "lengthHint":         .text("بالشات والمكالمة والروبوت. الأوامر تأكيدها قصير دايماً."),
            "modelLabel":         .text("مين بيكتب ردود الشات"),
            "modelAuto":          .text("تلقائي"),
            "modelBig":           .text("الكبير دايماً"),
            "modelHint":          .text("تلقائي: الخفيف للحكي العادي (أسرع)، والكبير لأي طلب بده أداة. المكالمة إلها موديلها."),
            "customLabel":        .text("تعليمات مخصّصة (اختياري)"),
            "customPlaceholder":  .text("مثلاً: كوني مرحة أكتر، أو رسمية بالردود، أو اختصري دايماً..."),
            "customHint":         .text("لو تركتها فاضية، بتستخدم ساندي شخصيتها الافتراضية اللطيفة."),
            "save":               .text("احفظ"),
            "reset":              .text("رجوع للشخصية الافتراضية"),
            "saved":              .text("انحفظ"),
            "saveError":          .text("ما قدرت أحفظ. جرّب كمان مرة."),
            "loadError":          .text("ما قدرت أجيب إعدادات الشخصية."),
        ],
        en: [
            "title":              .text("Sandy's Personality"),
            "intro":              .text("If you leave this untouched, Sandy keeps her default warm personality. Her Palestinian identity is always fixed and can't be changed."),
            "dialectLabel":       .text("Dialect"),
            "lengthLabel":        .text("Reply length"),
            "lengthAuto":         .text("Auto"),
            "lengthShort":        .text("Short"),
            "lengthNormal":       .text("Medium"),
            "lengthLong":         .text("Long"),
            "lengthHint":         .text("In the chat, on calls and on the robot. Commands are always confirmed briefly."),
            "modelLabel":         .text("Who writes chat replies"),
            "modelAuto":          .text("Automatic"),
            "modelBig":           .text("Always the big one"),
            "modelHint":          .text("Automatic: the light model for plain talk (faster), the big one for anything that needs a tool. Calls have their own model."),
            "customLabel":        .text("Custom instructions (optional)"),
            "customPlaceholder":  .text("e.g. be more playful, more formal, always keep it short..."),
            "customHint":         .text("Leave this empty to keep Sandy's default friendly personality."),
            "save":               .text("Save"),
            "reset":              .text("Reset to default personality"),
            "saved":              .text("Saved"),
            "saveError":          .text("Couldn't save. Try again."),
            "loadError":          .text("Couldn't load personality settings."),
        ]
    )
}
