import SwiftUI

extension EmailCodeReason: Identifiable {
    var id: String { rawValue }
}

/// A new account by email, or a forgotten password: the same two steps, since the server never
/// says whether an address has an account. His address, then the code mailed to it with the
/// password the account opens with.
struct EmailCodeSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let why: EmailCodeReason
    let onArrival: (SignInArrival) -> Void

    @State private var email: String
    /// The address a code was asked for; nil on the first step.
    @State private var askedFor: String?
    @State private var askedAt = Date.distantPast
    @State private var code = ""
    @State private var password = ""
    @State private var busy = false
    @State private var notice = ""

    /// The server mails no second code to an address sooner than this.
    private static let againAfter: TimeInterval = 60
    static let shortestPassword = 8

    init(why: EmailCodeReason, email: String, onArrival: @escaping (SignInArrival) -> Void) {
        self.why = why
        self.onArrival = onArrival
        _email = State(initialValue: email.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    var body: some View {
        SandySheet(title: lang.s("password.\(why.rawValue).title")) {
            if !notice.isEmpty { SandyNotice(notice, kind: .gentleWarning) }
            if let askedFor { codeStep(askedFor) } else { emailStep }
        }
    }

    private var emailStep: some View {
        SheetSection(title: lang.s("auth.email"), note: lang.s("password.email.note")) {
            TextField(lang.s("auth.email"), text: $email)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.emailAddress)
                .textContentType(.emailAddress)
                .submitLabel(.send)
                .onSubmit { ask() }
                .sheetField()
            SandyButton(title: lang.s("password.send"), systemImage: "envelope", isLoading: busy,
                        fillWidth: true) { ask() }
                .disabled(busy || email.isEmpty)
        }
    }

    @ViewBuilder
    private func codeStep(_ address: String) -> some View {
        // Isolated, so the address keeps its order inside the Arabic line.
        SheetSection(title: lang.s("password.code"),
                     note: String(format: lang.s("password.code.\(why.rawValue)"), "\u{2068}\(address)\u{2069}")) {
            TextField(lang.s("password.code"), text: $code)
                .keyboardType(.numberPad)
                .textContentType(.oneTimeCode)
                .sheetField()
        }
        SheetSection(title: lang.s("password.new"),
                     note: lang.s(why == .signup ? "password.new.note" : "password.forgot.note")) {
            SecureField(lang.s("password.new"), text: $password)
                .textContentType(.newPassword)
                .submitLabel(.go)
                .onSubmit { confirm(address) }
                .sheetField()
        }
        SandyButton(title: lang.s("password.open"), systemImage: "arrow.right.circle.fill", isLoading: busy,
                    fillWidth: true) { confirm(address) }
            .disabled(busy || code.isEmpty || password.count < Self.shortestPassword)
        HStack {
            TimelineView(.periodic(from: askedAt, by: 1)) { now in
                Button(lang.s("password.again")) { ask(again: true) }
                    .disabled(busy || now.date.timeIntervalSince(askedAt) < Self.againAfter)
            }
            Spacer()
            Button(lang.s("password.otherEmail")) { askedFor = nil; code = ""; notice = "" }
                .disabled(busy)
        }
        .font(Theme.Typography.subheadline)
        .frame(minHeight: 44)
    }

    private func ask(again: Bool = false) {
        let address = email.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !address.isEmpty else { return }
        run {
            try await state.api.askForCode(email: address, why: why)
            askedFor = address
            askedAt = Date()
            code = ""
            if again { notice = lang.s("password.again.done") }
        }
    }

    private func confirm(_ address: String) {
        guard !code.isEmpty, password.count >= Self.shortestPassword else { return }
        run {
            let arrival = try await state.api.confirmEmail(address, code: Digits.latin(code), password: password)
            dismiss()
            onArrival(arrival)
        }
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        notice = ""
        Task {
            do { try await work() } catch {
                notice = AuthView.authErrorText(error, ar: lang.lang == .ar)
            }
            busy = false
        }
    }
}
