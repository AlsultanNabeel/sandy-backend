import Foundation

// Namespace: errors — what the app says itself when a call fails (Core/Networking,
// Core/Auth, Core/Cache, Services/GeminiLiveManager). Read off the main thread too, through
// `L10nErrors.s`, which takes the app's language as `AppLocale.lang` sees it.
enum L10nErrors {
    static let ns = "errors"

    static func s(_ key: String) -> String { translate(AppLocale.lang, "\(ns).\(key)") }

    static let table = L10nTable(
        ar: [
            "sessionEnded": .text("انتهت الجلسة، سجّل دخولك من جديد."),
            "connection": .text("ما قدرت أوصل للخادم. تأكّد من الإنترنت وجرّب كمان مرة."),
            "badAddress": .text("عنوان غير صالح"),
            "unreadable": .text("ما قدرت أفهم رد الخادم."),
            "code": .text("صار خطأ (%@)"),
            "generic": .text("صار خطأ"),
            "sorry": .text("معلش، صار خطأ."),
            "replyCut": .text("الرد انقطع قبل ما يكمل. جرّب كمان مرة."),
            "voiceUnavailable": .text("صوت غير متاح (%@)"),
            "imageFailed": .text("ما قدرت أرسم الصورة"),
            "imageEditFailed": .text("ما قدرت أعدّل الصورة"),
            "verifyFailed": .text("فشل التحقّق"),
            "googleVerifyFailed": .text("فشل التحقّق من جوجل"),
            "signupFailed": .text("فشل إنشاء الحساب"),
            "wrongCredentials": .text("بيانات الدخول غلط"),
            "googleMissing": .text("الدخول بجوجل مش مركّب بهالنسخة"),
            "googleWindow": .text("ما قدرنا نفتح نافذة جوجل"),
            "googleNoToken": .text("ما رجع توكن من جوجل"),
            "deviceNotSent": .text("الأمر ما وصل للجهاز. جرّب كمان شوي."),
            "liveAudioCut": .text("انقطع الصوت"),
            "liveConnectionLost": .text("انقطع الاتصال"),
            "liveAudioFailed": .text("ما قدرت أشغّل الصوت"),
        ],
        en: [
            "sessionEnded": .text("Your session ended, please sign in again."),
            "connection": .text("Couldn't reach the server. Check your internet and try again."),
            "badAddress": .text("Invalid address"),
            "unreadable": .text("Couldn't read the server's reply."),
            "code": .text("Something went wrong (%@)"),
            "generic": .text("Something went wrong"),
            "sorry": .text("Sorry, something went wrong."),
            "replyCut": .text("The reply was cut off before it finished. Try again."),
            "voiceUnavailable": .text("Voice unavailable (%@)"),
            "imageFailed": .text("Couldn't make the picture"),
            "imageEditFailed": .text("Couldn't edit the picture"),
            "verifyFailed": .text("Verification failed"),
            "googleVerifyFailed": .text("Google verification failed"),
            "signupFailed": .text("Couldn't create the account"),
            "wrongCredentials": .text("Wrong sign-in details"),
            "googleMissing": .text("The GoogleSignIn package isn't in the project"),
            "googleWindow": .text("Couldn't open the Google window"),
            "googleNoToken": .text("Google sent back no token"),
            "deviceNotSent": .text("The command didn't reach the device. Try again in a moment."),
            "liveAudioCut": .text("The audio dropped"),
            "liveConnectionLost": .text("The connection dropped"),
            "liveAudioFailed": .text("I couldn't start the audio"),
        ]
    )
}
