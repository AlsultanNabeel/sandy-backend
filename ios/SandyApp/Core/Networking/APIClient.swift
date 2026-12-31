import Foundation
import os

/// Talks to the Sandy backend; endpoints live in the `APIClient+<Feature>` extensions.
final class APIClient {
    /// `waitsForConnectivity` OFF on purpose: with it on, timeouts are ignored offline (endless
    /// spinner); `sendWithRetry` handles handover. Not private: the extensions send through it.
    /// A `var` only so the app tests can route it through a stub (`SandyAppTests/StubNetwork`).
    static var session: URLSession = URLSession(configuration: .default)

    /// Retries for idempotent methods only: retrying a POST could create a task twice.
    static let idempotentMethods: Set<String> = ["GET", "HEAD"]
    static let maxRetries = 2

    var baseURL: String {
        didSet { if mirrorsShared { SharedAuth.mirror(baseURL: baseURL) } }
    }
    /// يُحفظ تلقائياً بالـKeychain المشترك (nil = خروج)، فالويدجت والمشاركة بيقروه.
    var token: String? {
        get { tokenLock.withLock { kept } }
        set { tokenLock.withLock { kept = newValue; tokenStore.save(newValue) } }
    }
    /// Answers land on other threads: the token is read, compared and written under one lock.
    private let tokenLock = NSLock()
    private var kept: String?
    /// The token `replaceToken` is having replaced: a 401 on it meanwhile is not the session's end.
    private var beingReplaced: String?
    /// Where the token is kept (the shared Keychain) and whether the address is mirrored for
    /// the widget and the share extension. A test passes its own, so it never signs the app out.
    private let tokenStore: TokenStore
    private let mirrorsShared: Bool

    var onUnauthorized: (() -> Void)?
    /// The account has not agreed to the AI services (a new version of what is sent, or a yes
    /// this phone only thought it had): the server refuses with 403 `consent_needed`.
    var onConsentNeeded: (() -> Void)?
    /// The server no longer serves this version of the app (a 426, `update_app`).
    var onUpdateRequired: (() -> Void)?

    /// The header that says which app this is (`AppInfo.wire`), and the server's code for
    /// an app too old to serve, on HTTP and on the call's socket alike.
    static let wireHeader = "X-Sandy-App"
    static let updateCode = "update_app"
    /// The server's code for an account that has not agreed yet, on HTTP and the call's socket.
    static let consentCode = "consent_needed"

    /// مفكوكة من حمولة الـJWT بلا تحقّق — للعرض والربط فقط (مثلاً app_user_id لـRevenueCat).
    var currentUserId: String? {
        guard let t = token else { return nil }
        let parts = t.split(separator: ".")
        guard parts.count == 3 else { return nil }
        var b64 = String(parts[1]).replacingOccurrences(of: "-", with: "+")
                                   .replacingOccurrences(of: "_", with: "/")
        while b64.count % 4 != 0 { b64 += "=" }   // JWT يحذف الحشو
        guard let data = Data(base64Encoded: b64),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }
        return obj["user_id"] as? String
    }

    init(baseURL: String, tokenStore: TokenStore = KeychainTokenStore(), mirrorsShared: Bool = true) {
        self.baseURL = baseURL
        self.tokenStore = tokenStore
        self.mirrorsShared = mirrorsShared
        // التعيين بالـinit ما يشغّل didSet.
        self.kept = tokenStore.load()
        // توكن قديم قبل مجموعة الوصول المشتركة: إعادة الحفظ بتنقله للإضافات.
        if token != nil { tokenStore.save(token) }
        if mirrorsShared { SharedAuth.mirror(baseURL: baseURL) }
    }

    /// Moves to the other server keeping each one's sign-in: this server's token waits in
    /// its slot, the other's comes back (none the first time). The shared slot the widget
    /// and the share extension read always holds the server in use, as does the mirrored
    /// address.
    func switchServer(to server: Backend.Server) {
        let current = Backend.Server(url: baseURL)
        guard server != current else { return }
        tokenStore.saveParked(token, current)
        baseURL = server.url
        token = tokenStore.loadParked(server)
        tokenStore.saveParked(nil, server)
    }

    /// Retries only transport failures on safe methods; never cancellation or server errors.
    static func sendWithRetry(_ req: URLRequest,
                              method: String) async throws -> (Data, URLResponse) {
        var attempt = 0
        while true {
            do {
                return try await session.data(for: req)
            } catch let error as URLError {
                // `.timedOut` retries the whole timeout, so callers the user waits on pass a short one.
                let retryable: Set<URLError.Code> = [
                    .networkConnectionLost, .timedOut, .cannotConnectToHost,
                    .dnsLookupFailed, .notConnectedToInternet,
                ]
                guard idempotentMethods.contains(method),
                      retryable.contains(error.code),
                      attempt < maxRetries
                else { throw error }
                attempt += 1
                // Back off so a handover can settle. `try`, not `try?`: this sleep is the loop's
                // only cancellation checkpoint.
                try await Task.sleep(nanoseconds: UInt64(attempt) * 400_000_000)
            }
        }
    }

    // النقل الأساسي: منطق الشبكة والأخطاء مكتوب مرة واحدة هون.
    /// نداء بيرجّع البايتات زي ما هي — للردود اللي مش JSON.
    func rawGet(_ path: String, timeout: TimeInterval = 15) async throws -> Data {
        try await perform(path, method: "GET", bodyData: nil,
                          auth: true, timeout: timeout)
    }

    /// A POST whose answer is bytes, not JSON.
    func rawPost(_ path: String, body: any Encodable, timeout: TimeInterval) async throws -> Data {
        try await perform(path, method: "POST", bodyData: try JSONEncoder().encode(body),
                          auth: true, timeout: timeout)
    }

    private func perform(_ path: String,
                         method: String,
                         bodyData: Data?,
                         auth: Bool,
                         timeout: TimeInterval = 30,
                         bearer: String? = nil) async throws -> Data {
        try await exchange(path, method: method, bodyData: bodyData, auth: auth, timeout: timeout,
                           bearer: bearer).data
    }

    /// A GET sent with the copy it has (`If-None-Match: etag`): nil when the server answers 304,
    /// nothing changed; else the new body and its ETag.
    func fetchIfChanged<T: Decodable>(_ path: String, etag: String?) async throws -> (value: T, etag: String?)? {
        let got = try await exchange(path, method: "GET", bodyData: nil, auth: true, ifNoneMatch: etag)
        if got.status == 304 { return nil }
        do {
            return (try JSONDecoder().decode(T.self, from: got.data), got.etag)
        } catch {
            throw APIError(message: L10nErrors.s("unreadable"), kind: .server)
        }
    }

    private func exchange(_ path: String,
                          method: String,
                          bodyData: Data?,
                          auth: Bool,
                          timeout: TimeInterval = 30,
                          bearer: String? = nil,
                          ifNoneMatch: String? = nil) async throws -> Exchanged {
        // `bearer` lets sign-out send a request after `token` is already cleared.
        let sentToken = auth ? (bearer ?? token) : nil
        var req = try prepared(path, method: method, timeout: timeout, token: sentToken)
        if let ifNoneMatch {
            // Asked of the server itself, so its 304 comes back here and not from the phone's cache.
            req.cachePolicy = .reloadIgnoringLocalCacheData
            req.setValue(ifNoneMatch, forHTTPHeaderField: "If-None-Match")
        }
        req.httpBody = bodyData

        let data: Data
        let resp: URLResponse
        do {
            (data, resp) = try await Self.sendWithRetry(req, method: method)
        } catch let urlError as URLError {
            throw Self.notReached(urlError)
        }
        let code = try accepted(resp, body: data, sent: sentToken, auth: auth)
        return Exchanged(data: data, status: code,
                         etag: (resp as? HTTPURLResponse)?.value(forHTTPHeaderField: "ETag"))
    }

    /// What came back for a request that went through: the body, the status and the ETag.
    private struct Exchanged {
        let data: Data
        let status: Int
        let etag: String?
    }

    // The rules every request shares, those built by hand too (an upload with its progress, the
    // reply's stream, her voice): the headers, the error for no connection, and what the status
    // means.

    func prepared(_ path: String, method: String, timeout: TimeInterval, token: String?) throws -> URLRequest {
        guard let url = URL(string: baseURL + path) else { throw APIError(message: L10nErrors.s("badAddress")) }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = timeout
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token { req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        req.setValue(TimeZone.current.identifier, forHTTPHeaderField: "X-Timezone")
        // The app's language: what the server says outside a reply (pushes, limits) is in it.
        req.setValue(AppLocale.lang.rawValue, forHTTPHeaderField: "X-Lang")
        // Which app this is, so the server can tell an old one to update.
        req.setValue(String(AppInfo.wire), forHTTPHeaderField: Self.wireHeader)
        return req
    }

    /// Offline, timeout or dropped connection: one "check your internet" error. A cancellation
    /// keeps its identity, so callers can suppress it instead of showing "couldn't load".
    static func notReached(_ error: URLError, line: String = "connection") -> Error {
        error.code == .cancelled ? error : APIError(message: L10nErrors.s(line),
                                                    code: error.code == .timedOut ? "timed_out" : nil,
                                                    kind: .connection)
    }

    /// The status of an answer that went through; throws what the server refused, in its own
    /// sentence, else in ours (the code goes to the log, never to the screen).
    @discardableResult
    func accepted(_ resp: URLResponse, body data: Data, sent sentToken: String?, auth: Bool = true) throws -> Int {
        followDialect(resp, sent: sentToken)
        keepRenewed(resp, sent: sentToken)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let machine = Self.nonEmpty(body?["error"] as? String)
        let human = Self.nonEmpty(body?["message"] as? String)

        // This app is older than the server still serves: every screen gives way to «update».
        if code == 426 || machine == Self.updateCode {
            onUpdateRequired?()
            throw APIError(message: human ?? L10nUpdate.s("line"), code: Self.updateCode,
                           kind: .updateRequired, status: code)
        }
        // 401 على طلب موثَّق = الجلسة ماتت؛ على طلب مش موثَّق = دخول فشل (رمزه يوصل لـ`friendlyAuthError`).
        if code == 401 && auth {
            // Only the current session dying signs out; a request with an older token (across a
            // sign-out/sign-in) must not end the new session.
            if let s = sentToken, tokenLock.withLock({ s == kept && s != beingReplaced }) { onUnauthorized?() }
            throw APIError(message: human ?? L10nErrors.s("sessionEnded"),
                           code: machine, kind: .unauthorized, status: code)
        }
        if code == 403 && auth && machine == Self.consentCode {
            if let s = sentToken, s == token { onConsentNeeded?() }
            throw APIError(message: human ?? L10nErrors.s("consentNeeded"),
                           code: machine, kind: .consentNeeded, status: code)
        }
        if code >= 400 {
            // `message` للعرض، `error` رمز آلي للتفريع.
            if human == nil {
                Self.log.error("\(resp.url?.path ?? "", privacy: .public): \(code) \(machine ?? "", privacy: .public)")
            }
            let wait = (resp as? HTTPURLResponse)?.value(forHTTPHeaderField: "Retry-After")
                .flatMap { TimeInterval($0.trimmingCharacters(in: .whitespaces)) }
            // 502 to 504: the server is not there for a moment (it restarts, or the turn is long).
            throw APIError(message: human ?? L10nErrors.s((502...504).contains(code) ? "restarting" : "failed"),
                           code: machine, kind: .server, status: code, retryAfter: wait)
        }
        return code
    }

    private static let log = Logger(subsystem: "com.sandy.app", category: "Network")

    /// Every other device signed out: the server ends all the account's tokens and answers with a
    /// new one for this phone. `pushToken` is this phone's, the one that keeps its notifications.
    func signOutOthers(pushToken: String?) async throws {
        try await replaceToken("/api/account/sign-out-others", body: ["push_token": pushToken ?? ""])
    }

    /// A new password: every other device is signed out, this phone goes on.
    func changePassword(current: String, new: String, pushToken: String?) async throws {
        try await replaceToken("/api/account/password",
                               body: ["current": current, "password": new, "push_token": pushToken ?? ""])
    }

    /// A call that ends every token of the account and answers with this phone's new one.
    private func replaceToken(_ path: String, body: [String: String]) async throws {
        struct Reply: Decodable { let token: String }
        let old = token
        tokenLock.withLock { beingReplaced = old }
        defer { tokenLock.withLock { beingReplaced = nil } }
        let reply: Reply = try await fetch(path, method: "POST", body: body)
        tokenLock.withLock {
            guard kept == old else { return }   // he signed out meanwhile: that stays
            kept = reply.token
            tokenStore.save(reply.token)
        }
    }

    /// The server renews a day-old token in this header of any signed-in response.
    static let renewedHeader = "X-Sandy-Token"

    /// Keeps the token the server renewed, when the one it renewed is still this session's
    /// (a reply to a request sent before a sign-out or a switch must not bring it back).
    func keepRenewed(_ resp: URLResponse, sent: String?) {
        guard let renewed = (resp as? HTTPURLResponse)?.value(forHTTPHeaderField: Self.renewedHeader),
              !renewed.isEmpty, let sent else { return }
        // Compared and written in one step: a sign-out in between must stay one.
        tokenLock.withLock {
            guard sent == kept else { return }
            kept = renewed
            tokenStore.save(renewed)
        }
    }

    /// The server names his dialect in this header of any signed-in response.
    static let dialectHeader = "X-Sandy-Dialect"

    /// The app speaks the dialect the server keeps, so one chosen in the chat, on a call or on
    /// another phone reaches it with the next answer. Not from an answer to another session.
    func followDialect(_ resp: URLResponse, sent: String?) {
        guard let name = (resp as? HTTPURLResponse)?.value(forHTTPHeaderField: Self.dialectHeader),
              let dialect = Dialect(rawValue: name), dialect != Dialect.current,
              let sent, tokenLock.withLock({ sent == kept }) else { return }
        Task { @MainActor in LanguageManager.shared.setDialect(dialect) }
    }

    /// nil لو فاضي، حتى `{"message": ""}` ما ينتصر على رمز فيه معلومة.
    private static func nonEmpty(_ s: String?) -> String? {
        guard let t = s?.trimmingCharacters(in: .whitespacesAndNewlines),
              !t.isEmpty else { return nil }
        return t
    }

    // السطح غير المطبوع (JSON عام). داخلي حتى توصله الامتدادات.
    func request(_ path: String,
                 method: String = "GET",
                 body: [String: Any]? = nil,
                 auth: Bool = true) async throws -> [String: Any] {
        let bodyData = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        let data = try await perform(path, method: method, bodyData: bodyData, auth: auth)
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    }

    // السطح المطبوع للقراءة. الحقول الاختيارية nil بتنحذف من الـJSON = «بلا تغيير».
    func fetch<T: Decodable>(_ path: String,
                             method: String = "GET",
                             body: (any Encodable)? = nil,
                             auth: Bool = true,
                             timeout: TimeInterval = 30) async throws -> T {
        let bodyData = try body.map { try JSONEncoder().encode($0) }
        let data = try await perform(path, method: method, bodyData: bodyData,
                                     auth: auth, timeout: timeout)
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw APIError(message: L10nErrors.s("unreadable"), kind: .server)
        }
    }

    /// A body already encoded (the outbox keeps writes as bytes on disk).
    func sendData(_ path: String, method: String, body: Data?) async throws {
        _ = try await perform(path, method: method, bodyData: body, auth: true)
    }

    // السطح المطبوع للتعديل: يرسل جسماً Encodable ويتحقق من رمز الحالة فقط.
    func send(_ path: String,
              method: String,
              body: (any Encodable)? = nil,
              auth: Bool = true,
              bearer: String? = nil) async throws {
        let bodyData = try body.map { try JSONEncoder().encode($0) }
        _ = try await perform(path, method: method, bodyData: bodyData, auth: auth, bearer: bearer)
    }
}
