import Foundation
import Security

// الإضافة ما بتشوف من كود التطبيق إلا الشكل واللهجة: التوكن من الـKeychain المشترك والعنوان من مجموعة
// التطبيقات. المفاتيح لازم تطابق Keychain.swift و SharedAuth.swift بالتطبيق.

enum ShareText {
    static let appGroup = "group.com.sandy.app"

    /// لغة التطبيق (بيكتبها للويدجت)، وإلا لغة الجهاز.
    static var isArabic: Bool {
        if let lang = UserDefaults(suiteName: appGroup)?.string(forKey: "app_lang") {
            return lang != "en"
        }
        return Locale.current.language.languageCode?.identifier == "ar"
    }

    static func t(_ ar: String, _ en: String) -> String { said(isArabic, ar, en) }
}

enum ShareError: LocalizedError {
    case signedOut
    case limit
    case updateApp
    case connection
    case fileTooBig, fileUnreadable
    case server(String?)

    var errorDescription: String? {
        switch self {
        case .signedOut:
            return ShareText.t("افتح ساندي وسجّل دخول أول، وبعدين جرّب كمان مرة.",
                               "Open Sandy and sign in first, then try again.")
        case .limit:
            return ShareText.t("خلصت رسائل اليوم. جرّب بكرا.",
                               "You've reached today's limit. Try again tomorrow.")
        case .updateApp:
            return ShareText.t("نسخة ساندي عندك قديمة. حدّثها من TestFlight أو App Store وجرّب كمان مرة.",
                               "Your version of Sandy is out of date. Update it from TestFlight or the App Store and try again.")
        case .connection:
            return ShareText.t("تعذّر الاتصال. تأكد من الإنترنت وجرّب كمان مرة.",
                               "Couldn't connect. Check your internet and try again.")
        case .fileTooBig:
            return ShareText.t("الملف كبير. أكبر ملف بتقراه ساندي خمسة ميجا.",
                               "The file is too big. Sandy reads files up to 5 MB.")
        case .fileUnreadable:
            return ShareText.t("ما قدرت أقرا الملف. إذا هو على آيكلاود افتحه أول وبعدين جرّب.",
                               "I couldn't read the file. If it's in iCloud, open it first, then try again.")
        case .server(let message):
            return message ?? ShareText.t("صار خطأ، جرّب كمان مرة.", "Something went wrong, try again.")
        }
    }
}

struct ShareAPI {
    /// نفس عنصر الـKeychain بـ SandyApp/Core/Auth/Keychain.swift.
    static let keychainService = "com.sandy.app"
    static let keychainAccount = "auth.token"
    static let baseURLKey = "share_base_url"
    /// نفس الافتراضي بـ SandyApp/Core/Networking/Backend.swift.
    static let defaultURL = "https://sandy-robot-3da0693d32f7.herokuapp.com"
    /// Which app this is, said to the server as `X-Sandy-App`. Must equal `AppInfo.wire` in
    /// the app (the extension cannot see it); a test holds them equal.
    static let wire = 2

    let baseURL: String
    let token: String

    /// nil = مش مسجّل دخول (أو ما فتح التطبيق من وقت ما انضافت الإضافة).
    static func load() -> ShareAPI? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
            kSecAttrAccessGroup as String: ShareText.appGroup,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data,
              let token = String(data: data, encoding: .utf8), !token.isEmpty else { return nil }
        let store = UserDefaults(suiteName: ShareText.appGroup)
        let saved = store?.string(forKey: baseURLKey) ?? ""
        return ShareAPI(baseURL: saved.isEmpty ? defaultURL : saved, token: token)
    }

    /// رموز الحالة بتتحوّل لـ ShareError.
    func post(_ path: String, _ body: [String: Any], timeout: TimeInterval = 60) async throws -> [String: Any] {
        guard let url = URL(string: baseURL + path) else { throw ShareError.server(nil) }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = timeout
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue(ShareText.isArabic ? "ar" : "en", forHTTPHeaderField: "X-Lang")
        req.setValue(String(Self.wire), forHTTPHeaderField: "X-Sandy-App")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)

        let data: Data
        let resp: URLResponse
        do {
            (data, resp) = try await URLSession.shared.data(for: req)
        } catch {
            throw ShareError.connection
        }
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        switch code {
        case 200..<300: return json
        case 401: throw ShareError.signedOut
        // Too old an app for the server: the server's own sentence, else ours.
        case 426: throw (json["message"] as? String).map { ShareError.server($0) } ?? ShareError.updateApp
        // The server says which limit it is (today's, or a short pause between requests).
        case 429: throw (json["message"] as? String).map { ShareError.server($0) } ?? ShareError.limit
        default: throw ShareError.server(json["message"] as? String)
        }
    }
}
