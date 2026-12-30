import SwiftUI
import AuthenticationServices

/// The way in: her, her name, and Apple, Google or his email (`EmailSignInSheet`). There is no
/// field for the server's address: it could send his password and voice to a server not ours.
struct AuthView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var error = ""
    @State private var byEmail = false

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.lg) {
                SandyScene(mood: "happy")
                VStack(spacing: Theme.Spacing.sm) {
                    Image(lang.lang == .ar ? "WordArabic" : "WordEnglish")
                        .resizable()
                        .scaledToFit()
                        .frame(height: 68)
                        .accessibilityLabel(lang.s("auth.title"))
                        .accessibilityAddTraits(.isHeader)
                    Text(lang.s("auth.tagline")).foregroundColor(Theme.Colors.quiet)
                }
                VStack(spacing: Theme.Spacing.sm) {
                    SignInWithAppleButton(.signIn, onRequest: { $0.requestedScopes = [.fullName, .email] },
                                          onCompletion: handleApple)
                        .signInWithAppleButtonStyle(.white)
                        .frame(height: 52)
                        .clipShape(Capsule())
                    Button(action: googleSignIn) {
                        HStack(spacing: Theme.Spacing.sm) {
                            Image("GoogleG").resizable().frame(width: 20, height: 20)
                            Text(lang.s("auth.google")).font(Theme.Typography.strong)
                        }
                        // Google's own dark button: its colours are its rule, not ours.
                        .foregroundColor(Color(hex: 0xE3E3E3))
                        .frame(maxWidth: .infinity, minHeight: 52)
                        .background(Capsule().fill(Color(hex: 0x131314)))
                        .overlay(Capsule().stroke(Color(hex: 0x8E918F), lineWidth: 1))
                    }
                    .buttonStyle(PressScale())
                    Button(lang.s("auth.byEmail")) { byEmail = true }
                        .buttonStyle(.sandyLink)
                    if !error.isEmpty { SandyNotice(error, kind: .gentleWarning) }
                }
                .padding(.horizontal, Theme.Spacing.lg)
            }
            .padding(.bottom, Theme.Spacing.lg)
            .frame(maxWidth: 520)
            .frame(maxWidth: .infinity)
        }
        .scrollBounceBehavior(.basedOnSize)
        .background(SandyBackground())
        // On the right in both languages: she waves with a sign over her other side.
        .overlay(alignment: lang.lang == .ar ? .topLeading : .topTrailing) {
            LanguageToggle().frame(width: 116).padding(.horizontal, Theme.Spacing.lg)
        }
        .sheet(isPresented: $byEmail) { EmailSignInSheet() }
    }

    private func googleSignIn() {
        error = ""
        Task {
            do {
                let idToken = try await GoogleAuth.signIn()
                let arrival = try await state.api.signInGoogle(idToken: idToken)
                state.routeAfterAuth(arrival)
            } catch {
                self.error = friendlyAuthError(error)
            }
        }
    }

    private func friendlyAuthError(_ error: Error) -> String {
        Self.authErrorText(error, ar: lang.lang == .ar)
    }

    /// بتفرّع على `code` مش `message` لأن الرسالة نص عربي بيتغيّر. Every code the sign-in
    /// routes answer has a sentence, so none reaches the user as a machine word.
    static func authErrorText(_ error: Error, ar: Bool) -> String {
        // He closed Google's or Apple's own window: nothing went wrong.
        let closed = ["com.google.GIDSignIn": -5,
                      ASAuthorizationError.errorDomain: ASAuthorizationError.canceled.rawValue]
        if closed[(error as NSError).domain] == (error as NSError).code { return "" }
        let apiError = error as? APIError
        let msg = apiError?.message ?? error.localizedDescription
        switch apiError?.code ?? msg {
        case "invalid_credentials": return ar ? "الإيميل أو كلمة السر غلط." : "Wrong email or password."
        case "auth_unavailable":    return ar ? "تعذّر الاتصال — جرّب بعد شوي." : "Service unavailable — try again."
        case "too_many_attempts":
            return ar ? "محاولات كتير — استنى ربع ساعة وجرّب كمان مرة."
                      : "Too many attempts — wait fifteen minutes and try again."
        case "invalid_token":
            return ar ? "ما قدرنا نتأكد من الدخول — جرّب كمان مرة."
                      : "Sign-in couldn't be verified — try again."
        case "auth_not_configured":
            return ar ? "هالطريقة للدخول مش متاحة هلأ — جرّب طريقة تانية."
                      : "This sign-in method isn't available right now — try another."
        default:                    return msg
        }
    }

    private func handleApple(_ result: Result<ASAuthorization, Error>) {
        if case let .failure(why) = result, friendlyAuthError(why).isEmpty { return }
        guard case let .success(authResult) = result,
              let cred = authResult.credential as? ASAuthorizationAppleIDCredential,
              let data = cred.identityToken,
              let idToken = String(data: data, encoding: .utf8) else {
            error = lang.s("auth.appleFailed"); return
        }
        let name = [cred.fullName?.givenName, cred.fullName?.familyName]
            .compactMap { $0 }.joined(separator: " ")
        Task {
            do {
                let arrival = try await state.api.signInApple(idToken: idToken, name: name)
                state.routeAfterAuth(arrival)
            } catch { self.error = friendlyAuthError(error) }
        }
    }
}
