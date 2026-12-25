import SwiftUI
import AuthenticationServices

/// شاشة الدخول بنظام تصميم ساندي، داخل `ScrollView` حتى تتصرّف سليم مع الكيبورد.
struct AuthView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var error = ""
    @State private var email = ""
    @State private var emailPassword = ""
    @State private var emailLoading = false
    @State private var appeared = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        ZStack {
            SandyBackground()

            ScrollView {
                VStack(spacing: Theme.Spacing.lg) {
                    HStack {
                        Spacer()
                        LanguageToggle().frame(width: 120)
                    }

                    VStack(spacing: Theme.Spacing.sm) {
                        ZStack {
                            SandyAvatar(size: 104, mood: .happy)
                        }
                        .frame(height: 150)
                        .accessibilityHidden(true)

                        Text(lang.s("auth.title"))
                            .font(.system(.largeTitle, design: .rounded, weight: .bold))
                            .foregroundColor(Theme.Colors.primaryText)
                            .multilineTextAlignment(.center)
                        Text(lang.s("auth.tagline"))
                            .font(.body)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.top, Theme.Spacing.lg)
                    .opacity(appeared ? 1 : 0)
                    .offset(y: appeared ? 0 : 10)

                    // بطاقة الدخول: أبل، جوجل، إيميل. حقل «عنوان الخادم» انشال عمدًا: كان بيقدر
                    // يوجّه كلمات السرّ والصوت ع خادم مش إلنا، وهو مكشوف قبل الدخول.
                    SandyCard {
                        VStack(spacing: Theme.Spacing.md) {
                            SignInWithAppleButton(.signIn,
                                onRequest: { $0.requestedScopes = [.fullName, .email] },
                                onCompletion: handleApple)
                                .frame(height: 50)
                                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control,
                                                            style: .continuous))
                                .signInWithAppleButtonStyle(scheme == .dark ? .white : .black)

                            Button { googleSignIn() } label: {
                                HStack(spacing: Theme.Spacing.sm) {
                                    Image(systemName: "g.circle.fill")
                                        .scaledFont(Theme.Icon.md, weight: .semibold)
                                    Text(lang.s("auth.google"))
                                        .font(Theme.Typography.button)
                                }
                                .foregroundColor(.black)
                                .frame(maxWidth: .infinity)
                                .frame(height: 50)
                                .background(Color.white)
                                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control,
                                                            style: .continuous))
                            }
                            .buttonStyle(.plain)

                            dividerLabel(lang.s("auth.orEmail"))

                            TextField(lang.s("auth.email"), text: $email)
                                .textFieldStyle(.plain)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .keyboardType(.emailAddress)
                                .textContentType(.emailAddress)
                                .modifier(SandyField())

                            SecureField(lang.s("auth.password"),
                                        text: $emailPassword)
                                .textFieldStyle(.plain)
                                .textContentType(.password)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .submitLabel(.go)
                                .onSubmit { emailAuth(isSignUp: false) }
                                .modifier(SandyField())

                            HStack(spacing: Theme.Spacing.sm) {
                                SandyButton(title: lang.s("auth.signIn"),
                                            systemImage: "arrow.right.circle.fill",
                                            isLoading: emailLoading,
                                            fillWidth: true) { emailAuth(isSignUp: false) }
                                SandyButton(title: lang.s("auth.signUp"),
                                            style: .secondary,
                                            fillWidth: true) { emailAuth(isSignUp: true) }
                            }

                            if !error.isEmpty {
                                SandyNotice(error, kind: .gentleWarning)
                            }
                        }
                    }
                    .opacity(appeared ? 1 : 0)
                    .offset(y: appeared ? 0 : 16)
                }
                .padding(Theme.Spacing.lg)
                .frame(maxWidth: 460)
                .frame(maxWidth: .infinity)
            }
            .scrollBounceBehavior(.basedOnSize)
            .scrollDismissesKeyboard(.interactively)
        }
        .onAppear {
            guard !appeared else { return }
            if reduceMotion { appeared = true; return }
            withAnimation(Animation.spring(response: 0.6, dampingFraction: 0.85).delay(0.05).reduced) {
                appeared = true
            }
        }
    }

    /// خطّ شعري رفيع للفاصل.
    private var hairline: some View {
        Rectangle()
            .fill(Theme.Colors.border)
            .frame(height: 1)
    }

    /// فاصل نصّي بخطّين رفيعين حوله.
    private func dividerLabel(_ text: String) -> some View {
        HStack(spacing: Theme.Spacing.sm) {
            hairline
            Text(text)
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .fixedSize()
            hairline
        }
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

    private func emailAuth(isSignUp: Bool) {
        let mail = email.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !emailLoading, !mail.isEmpty, !emailPassword.isEmpty else { return }
        emailLoading = true; error = ""
        Task {
            do {
                let arrival = isSignUp
                    ? try await state.api.signUpEmail(email: mail, password: emailPassword)
                    : try await state.api.signInEmail(email: mail, password: emailPassword)
                state.routeAfterAuth(arrival)
            } catch {
                self.error = friendlyAuthError(error)
            }
            emailLoading = false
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
        case "email_taken":
            return ar ? "هالإيميل مستعمل — جرّب تسجّل دخول."
                      : "Email already in use — try signing in."
        case "invalid_credentials": return ar ? "الإيميل أو كلمة السر غلط." : "Wrong email or password."
        case "weak_password":
            return ar ? "كلمة السر لازم ثمن خانات على الأقل."
                      : "Password must be at least 8 characters."
        case "invalid_email":       return ar ? "الإيميل مش صحيح." : "Invalid email."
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

// MARK: - حقل إدخال بنمط ساندي
/// سطح داكن + حدّ خفيف؛ يُستعمل مع `.textFieldStyle(.plain)`.
private struct SandyField: ViewModifier {
    func body(content: Content) -> some View {
        content
            .foregroundColor(Theme.Colors.primaryText)
            .padding(.vertical, Theme.Spacing.md)
            .padding(.horizontal, Theme.Spacing.md)
            .background(Theme.Colors.surface)
            .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                    .stroke(Theme.Colors.border, lineWidth: 1)
            )
    }
}
