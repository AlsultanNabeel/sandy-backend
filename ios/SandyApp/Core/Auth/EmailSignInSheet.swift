import SwiftUI

/// His email and password; a new account or a forgotten password is a code to his address
/// (`EmailCodeSheet`).
struct EmailSignInSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var email = ""
    @State private var password = ""
    @State private var busy = false
    @State private var error = ""
    @State private var codeFor: EmailCodeReason?

    private var mail: String { email.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        SandySheet(title: lang.s("auth.byEmail"),
                   action: SheetAction(title: lang.s("auth.signIn"), enabled: !mail.isEmpty && !password.isEmpty,
                                       busy: busy, run: signIn),
                   detents: [.large]) {
            SandyGroup(title: lang.s("auth.email")) {
                TextField(lang.s("auth.email"), text: $email)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.emailAddress)
                    .textContentType(.emailAddress)
                    .sandyField()
            }
            SandyGroup(title: lang.s("auth.password")) {
                SecureField(lang.s("auth.password"), text: $password)
                    .textContentType(.password)
                    .submitLabel(.go)
                    .onSubmit(signIn)
                    .sandyField()
            }
            if !error.isEmpty { SandyNotice(error, kind: .gentleWarning) }
            VStack(spacing: 0) {
                Button(lang.s("auth.forgot")) { codeFor = .forgot }
                Button(lang.s("auth.signUp")) { codeFor = .signup }
            }
            .buttonStyle(.sandyLink)
        }
        .sheet(item: $codeFor) { why in
            EmailCodeSheet(why: why, email: email) { state.routeAfterAuth($0) }
        }
    }

    private func signIn() {
        guard !busy, !mail.isEmpty, !password.isEmpty else { return }
        busy = true
        error = ""
        Task {
            do {
                state.routeAfterAuth(try await state.api.signInEmail(email: mail, password: password))
            } catch {
                self.error = AuthView.authErrorText(error, ar: lang.lang == .ar)
            }
            busy = false
        }
    }
}
