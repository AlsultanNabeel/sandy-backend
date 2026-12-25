import Foundation

// Namespace: auth — sign-in / dev-login screen strings. Mirrors the web
// dict/login.js (kept flat). FILLED by the AuthView migration.
//
// Usage:  Text(lang.s("auth.signIn"))
enum L10nAuth {
    static let ns = "auth"

    static let table = L10nTable(
        ar: [
            "title":        .text("ساندي"),
            "tagline":      .text("سكرتيرك الشخصي"),
            // `serverUrl` و`devLogin` و`ownerPassword` انحذفوا: أدوات تطوير
            // كانت مكشوفة بأول شاشة يشوفها الزبون. وحقل العنوان أخطرهن —
            // بيوجّه التطبيق كله، وبياناته معه، ع خادم مش إلنا.
            "appleFailed":  .text("فشل تسجيل الدخول بآبل"),
            "google":       .text("الدخول بجوجل"),
            "orEmail":      .text("أو بالإيميل"),
            "email":        .text("الإيميل"),
            "password":     .text("كلمة السر"),
            "signIn":       .text("دخول"),
            "signUp":       .text("حساب جديد"),
            "forgot":       .text("نسيت كلمة السر؟"),
        ],
        en: [
            "title":        .text("Sandy"),
            "tagline":      .text("Your personal secretary"),
            "appleFailed":  .text("Sign in with Apple failed"),
            "google":       .text("Sign in with Google"),
            "orEmail":      .text("or with email"),
            "email":        .text("Email"),
            "password":     .text("Password"),
            "signIn":       .text("Sign in"),
            "signUp":       .text("Sign up"),
            "forgot":       .text("Forgot password?"),
        ]
    )
}
