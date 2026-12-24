import Foundation

/// The app's public links and support address, in one place.
///
/// The pages are `site/` in the repository, published to GitHub Pages by
/// `.github/workflows/pages.yml` (`tests/test_app_public_links.py` checks each link names a
/// page that is there, and that every page gives `supportEmail`). Moving to our own domain is
/// `site` alone.
enum AppLinks {
    static let site = "https://alsultannabeel.github.io/sandy-backend"
    static let privacyPolicy = page("privacy.html")
    static let terms = page("terms.html")
    /// Where «Email us» writes to. Temporary until a support address of our own; the pages
    /// in `site/` give the same one.
    static let supportEmail = "ohnabeel@gmail.com"

    /// `site` and a page name are constants that always parse; the test pins both.
    private static func page(_ name: String) -> URL {
        guard let url = URL(string: site + "/" + name) else { preconditionFailure("bad page link: \(name)") }
        return url
    }
}

/// What a support note carries, so a problem can be traced to its build and phone.
enum AppInfo {
    /// The version the app says to the server, in `X-Sandy-App` and the call's hello
    /// (`app/api/compat.py` APP_CURRENT). Raise it by one when the app changes a contract the
    /// server must tell apart, never with the store build. The widget and the share extension
    /// keep their own copy (`wire`), held equal to this one by a test.
    static let wire = 2

    static var version: String {
        let info = Bundle.main.infoDictionary
        let short = info?["CFBundleShortVersionString"] as? String ?? "?"
        let build = info?["CFBundleVersion"] as? String ?? "?"
        return "\(short) (\(build))"
    }

    /// The model identifier, e.g. "iPhone14,2".
    static var device: String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { raw in
            String(bytes: raw.prefix { $0 != 0 }, encoding: .utf8) ?? ""
        }
    }

    static var system: String {
        "iOS " + ProcessInfo.processInfo.operatingSystemVersionString
    }
}
