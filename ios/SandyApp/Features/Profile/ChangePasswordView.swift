import SwiftUI

/// «غيّر كلمة السر» on the account screen, for an account that has one.
struct ChangePasswordRow: View {
    @EnvironmentObject var lang: LanguageManager
    @State private var open = false
    @State private var done = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SectionHeader(title: lang.s("auth.password"))
            SandyButton(title: lang.s("password.change"), systemImage: "key", style: .secondary,
                        fillWidth: true) { done = false; open = true }
            if done { SandyNotice(lang.s("password.change.done")) }
        }
        .sheet(isPresented: $open) { ChangePasswordSheet { done = true } }
    }
}

/// The current password and the new one. The other devices are signed out; this phone goes on.
private struct ChangePasswordSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let onDone: () -> Void

    @State private var current = ""
    @State private var password = ""
    @State private var busy = false
    @State private var notice = ""

    private var ready: Bool { !current.isEmpty && password.count >= EmailCodeSheet.shortestPassword }

    var body: some View {
        SandySheet(title: lang.s("password.change"),
                   action: SheetAction(title: lang.s("common.save"), enabled: ready, busy: busy, run: save)) {
            if !notice.isEmpty { SandyNotice(notice, kind: .gentleWarning) }
            SheetSection(title: lang.s("password.current"), note: lang.s("password.current.note")) {
                SecureField(lang.s("password.current"), text: $current)
                    .textContentType(.password)
                    .sheetField()
            }
            SheetSection(title: lang.s("password.new"),
                         note: lang.s("password.new.note") + " " + lang.s("password.change.note")) {
                SecureField(lang.s("password.new"), text: $password)
                    .textContentType(.newPassword)
                    .submitLabel(.done)
                    .onSubmit(save)
                    .sheetField()
            }
        }
    }

    private func save() {
        guard ready, !busy else { return }
        busy = true
        notice = ""
        Task {
            do {
                try await state.api.changePassword(current: current, new: password,
                                                   pushToken: NotificationManager.shared.lastDeviceToken)
                onDone()
                dismiss()
            } catch {
                notice = AuthView.authErrorText(error, ar: lang.lang == .ar)
            }
            busy = false
        }
    }
}
