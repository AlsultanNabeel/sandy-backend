import Foundation

/// رد نقاط المصادقة: توكن الجلسة + هل خلص التعارف + هل لسا لازم نسأله الموافقة.
private struct AuthResponse: Decodable {
    let token: String?
    let onboardingDone: Bool?
    let consentNeeded: Bool?

    enum CodingKeys: String, CodingKey {
        case token
        case onboardingDone = "onboarding_done"
        case consentNeeded = "consent_needed"
    }

    /// No answer about the consent asks it: a missing yes is never taken for one.
    var arrival: SignInArrival {
        SignInArrival(onboardingDone: onboardingDone ?? false, consentNeeded: consentNeeded ?? true)
    }
}

/// Why a code is mailed; the server's own words.
enum EmailCodeReason: String { case signup, forgot }

struct SignInDetails: Decodable {
    let email: String
    let hasPassword: Bool

    enum CodingKeys: String, CodingKey {
        case email
        case hasPassword = "has_password"
    }
}

/// Where a fresh sign-in goes next (`AppState.routeAfterAuth`).
struct SignInArrival {
    let onboardingDone: Bool
    let consentNeeded: Bool
}

private struct PersonaResponse: Decodable {
    let dialect: String?
    let customInstructions: String?
    let replyModel: String?
    let replyLength: String?
    let dialects: [DialectRow]?

    struct DialectRow: Decodable {
        let key: String?
        let label: String?
    }

    enum CodingKeys: String, CodingKey {
        case dialect
        case customInstructions = "custom_instructions"
        case replyModel = "reply_model"
        case replyLength = "reply_length"
        case dialects
    }
}

private struct SubscriptionResponse: Decodable {
    let status: String?
    let plan: String?
    let isSubscriber: Bool?

    enum CodingKeys: String, CodingKey {
        case status, plan
        case isSubscriber = "is_subscriber"
    }
}

private struct DailyNudgeResponse: Decodable {
    let kind: String?
    let qid: String?
    let text: String?
}

private struct OnboardingResponse: Decodable {
    let done: Bool?
    let preferredName: String?
    let interests: [String]?
    let name: String?
    let consentNeeded: Bool?

    enum CodingKeys: String, CodingKey {
        case done, interests, name
        case preferredName = "preferred_name"
        case consentNeeded = "consent_needed"
    }
}

private struct OnboardingSaveBody: Encodable {
    let preferredName: String
    let interests: [String]

    enum CodingKeys: String, CodingKey {
        case interests
        case preferredName = "preferred_name"
    }
}

private struct FeaturesResponse: Decodable {
    let hidden: [String]?
    let on: [String]?
}

/// What the server says about features for this account: those the owner hid app-wide,
/// and the feature switches on for it (`utils/flags.py`).
struct ServerFeatures: Codable, Equatable {
    var hidden: Set<String> = []
    var on: Set<String> = []
}

extension APIClient {
    // لا `devLogin`: كل طرق الدخول (أبل، جوجل، إيميل) بتعطي حسابًا حقيقيًا.

    func signInApple(idToken: String, name: String) async throws -> SignInArrival {
        let r: AuthResponse = try await fetch("/api/auth/apple", method: "POST",
                                              body: ["id_token": idToken, "name": name], auth: false)
        guard let t = r.token else { throw APIError(message: L10nErrors.s("verifyFailed")) }
        token = t
        return r.arrival
    }

    func signInGoogle(idToken: String) async throws -> SignInArrival {
        let r: AuthResponse = try await fetch("/api/auth/google", method: "POST",
                                              body: ["id_token": idToken], auth: false)
        guard let t = r.token else { throw APIError(message: L10nErrors.s("googleVerifyFailed")) }
        token = t
        return r.arrival
    }

    /// A code mailed to the address, for a new account or a forgotten password. The answer never
    /// says whether the address has an account.
    func askForCode(email: String, why: EmailCodeReason) async throws {
        try await send("/api/auth/email/code", method: "POST",
                       body: ["email": email, "why": why.rawValue], auth: false)
    }

    /// The code typed back, with the password the account opens with from now on.
    func confirmEmail(_ email: String, code: String, password: String) async throws -> SignInArrival {
        let r: AuthResponse = try await fetch("/api/auth/email/confirm", method: "POST",
                                              body: ["email": email, "code": code, "password": password],
                                              auth: false)
        guard let t = r.token else { throw APIError(message: L10nErrors.s("signupFailed")) }
        token = t
        return r.arrival
    }

    func signInEmail(email: String, password: String) async throws -> SignInArrival {
        let r: AuthResponse = try await fetch("/api/auth/email/login", method: "POST",
                                              body: ["email": email, "password": password], auth: false)
        guard let t = r.token else { throw APIError(message: L10nErrors.s("wrongCredentials")) }
        token = t
        return r.arrival
    }

    /// The address the account opens with, and whether a password opens it.
    func signInDetails() async throws -> SignInDetails {
        try await fetch("/api/account")
    }

    // ── التنبيه اليومي + الدفع ──

    func getDailyNudge() async throws -> DailyNudge {
        let r: DailyNudgeResponse = try await fetch("/api/daily-nudge")
        let kind = DailyNudge.Kind(rawValue: r.kind ?? "none") ?? .none
        return DailyNudge(kind: kind,
                          qid: r.qid ?? "",
                          text: r.text ?? "")
    }

    func answerDailyNudge(qid: String, answer: String) async throws {
        try await send("/api/daily-nudge/answer", method: "POST",
                       body: ["qid": qid, "answer": answer])
    }

    /// Not today: the server skips it on all his devices.
    func skipDailyNudge(qid: String) async throws {
        try await send("/api/daily-nudge/skip", method: "POST", body: ["qid": qid])
    }

    // آمن للنداء المتكرّر (upsert).
    func registerPushToken(_ token: String) async throws {
        try await send("/api/push/register", method: "POST",
                       body: ["token": token, "platform": "ios"])
    }

    /// `bearer`: sign-out passes the token it is about to clear.
    func unregisterPushToken(_ token: String, bearer: String? = nil) async throws {
        try await send("/api/push/unregister", method: "POST",
                       body: ["token": token], bearer: bearer)
    }

    func getFeatures() async throws -> ServerFeatures {
        let r: FeaturesResponse = try await fetch("/api/features")
        return ServerFeatures(hidden: Set(r.hidden ?? []), on: Set(r.on ?? []))
    }

    func getSubscription() async throws -> SubscriptionStatus {
        let r: SubscriptionResponse = try await fetch("/api/subscription")
        return SubscriptionStatus(status: r.status ?? "none",
                                  plan: r.plan ?? "",
                                  isSubscriber: r.isSubscriber ?? false)
    }

    /// مهلة قصيرة لأن الإقلاع مستنّي هالطلب؛ مع إعادتين أقصاها حوالي ٢٥ ثانية.
    func getOnboarding() async throws -> OnboardingData {
        let r: OnboardingResponse = try await fetch("/api/onboarding", timeout: 8)
        return OnboardingData(done: r.done ?? false,
                              preferredName: r.preferredName ?? "",
                              interests: r.interests ?? [],
                              name: r.name ?? "",
                              consentNeeded: r.consentNeeded ?? true)
    }

    /// His yes on the consent screen, kept on the account so no other phone asks again.
    func giveConsent() async throws {
        try await send("/api/consent", method: "POST")
    }

    func saveOnboarding(preferredName: String, interests: [String]) async throws {
        try await send("/api/onboarding", method: "POST",
                       body: OnboardingSaveBody(preferredName: preferredName, interests: interests))
    }

    func getPersona() async throws -> PersonaData {
        let r: PersonaResponse = try await fetch("/api/persona")
        let dialects = (r.dialects ?? []).map {
            DialectOption(key: $0.key ?? "", label: $0.label ?? "")
        }
        return PersonaData(dialect: r.dialect ?? "palestinian",
                           customInstructions: r.customInstructions ?? "",
                           replyModel: r.replyModel ?? "auto",
                           replyLength: r.replyLength ?? "auto",
                           availableDialects: dialects)
    }

    /// تعليمات فاضية = رجوع للشخصية الافتراضية.
    func savePersona(dialect: String, customInstructions: String, replyModel: String,
                     replyLength: String) async throws {
        try await send("/api/persona", method: "POST",
                       body: ["dialect": dialect, "custom_instructions": customInstructions,
                              "reply_model": replyModel, "reply_length": replyLength])
    }
}
