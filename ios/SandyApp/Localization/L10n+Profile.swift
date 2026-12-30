import Foundation

// Namespace: profile — the account screen (drops in LanguageToggle). Holds the
// warm identity copy (avatar + preferred name + interests + edit sheet). FILLED.
//
// Usage:  Text(lang.s("profile.title"))
enum L10nProfile {
    static let ns = "profile"

    static let table = L10nTable(
        ar: [
            "group.knows":       .text("شو بتعرف عنك"),
            "group.own":         .text("بتشتغل لحالها"),
            "group.devices":     .text("الأجهزة"),
            "noInterests":       .text("لسا ما حكيتلها شو بتحب"),
            "settings":          .text("الإعدادات"),
            "display": .text("العرض"),
            "display.text": .text("حجم الخط"),
            "display.elements": .text("حجم العناصر"),
            "display.deviceSize": .text("حسب الجهاز"),
            "display.reset": .text("رجّع الأحجام زي الجهاز"),
            "display.previewTitle": .text("هيك رح يبين التطبيق"),
            "display.previewBody": .text("حرّك الشرائط وشوف الفرق فوراً."),
            "display.preview": .text("معاينة العرض"),
            "signOut":           .text("تسجيل الخروج"),
            "signOutAsk":        .text("أكيد بدك تطلع من حسابك؟"),
            "signOutUnsent":     .text("في تغييرات لسا ما وصلت"),
            "signOutUnsentNote": .text("ما قدرنا نبعتها هلأ. لو طلعت رح تضيع."),
            "signOutAnyway":     .text("اطلع وامسحها"),
            "nameFallback":      .text("صديق ساندي"),
            "interests":         .text("اهتماماتك"),
            "preferredNameEdit": .text("الاسم المفضّل"),
            "edit":              .text("تعديل الملف"),
            "namePlaceholder":   .text("شو بتحب ساندي تناديك؟"),
            "addInterest":       .text("ضيف اهتمام…"),
            "interestsHint":     .text("أضِف اهتمام واحد على الأقل ليعرفك ساندي أكتر."),
            "saveFailed":        .text("ما قدرت أحفظ التعديلات. جرّب كمان شوي."),
        ],
        en: [
            "group.knows":       .text("What she knows about you"),
            "group.own":         .text("What runs on its own"),
            "group.devices":     .text("Devices"),
            "noInterests":       .text("You haven't told her what you like yet"),
            "settings":          .text("Settings"),
            "display": .text("Display"),
            "display.text": .text("Text size"),
            "display.elements": .text("Element size"),
            "display.deviceSize": .text("Device size"),
            "display.reset": .text("Reset to device sizes"),
            "display.previewTitle": .text("This is how the app will look"),
            "display.previewBody": .text("Move the sliders and see it change."),
            "display.preview": .text("Display preview"),
            "signOut":           .text("Sign out"),
            "signOutAsk":        .text("Sign out of your account?"),
            "signOutUnsent":     .text("Some changes haven't been sent"),
            "signOutUnsentNote": .text("They couldn't be sent now. Signing out will lose them."),
            "signOutAnyway":     .text("Sign out and discard"),
            "nameFallback":      .text("Sandy's friend"),
            "interests":         .text("Your interests"),
            "preferredNameEdit": .text("Preferred name"),
            "edit":              .text("Edit profile"),
            "namePlaceholder":   .text("What would you like Sandy to call you?"),
            "addInterest":       .text("Add an interest…"),
            "interestsHint":     .text("Add at least one interest so Sandy can get to know you better."),
            "saveFailed":        .text("Couldn't save your changes. Try again shortly."),
        ]
    )
}
