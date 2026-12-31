import SwiftUI
import UIKit
import AVFAudio
import UserNotifications

extension OnboardingView {
    // ٥ — الأذونات
    var permissionsPage: some View {
        StagePage(mood: "calm", title: lang.s("onboarding.permsTitle"), line: lang.s("onboarding.permsBody")) {
            VStack(spacing: Theme.Spacing.md) {
                permission("bell", "onboarding.notif", notifStatus, allow: allowNotifications) {
                    notifStatus = .skipped
                }
                permission("mic", "onboarding.mic", micStatus, allow: allowMic) { micStatus = .skipped }
            }
            if !error.isEmpty { SandyNotice(error, kind: .gentleWarning) }
        }
    }

    /// One permission: why she asks, and «اسمح» or «مش هلّق»; once answered, what the answer was.
    private func permission(_ icon: String, _ key: String, _ status: PermissionState,
                            allow: @escaping () -> Void, later: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            SandyRow(icon: icon, title: lang.s(key + "Title"), detail: lang.s(key + "Body")) {
                switch status {
                case .idle: EmptyView()
                case .granted: RowValue(text: lang.s("onboarding.granted"))
                case .denied: rowLink("onboarding.openSettings", openSettings)
                case .skipped: rowLink("onboarding.allow", allow)
                }
            }
            if status == .idle {
                HStack(spacing: Theme.Spacing.sm) {
                    SandyButton(title: lang.s("onboarding.allow"), weight: .second, action: allow)
                    Button(lang.s("onboarding.notNow")) {
                        Haptics.play(.selection)
                        later()
                    }
                    .buttonStyle(.sandyLink)
                }
            }
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.sm)
        .cardSurface()
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: status)
    }

    private func rowLink(_ key: String, _ action: @escaping () -> Void) -> some View {
        Button(lang.s(key), action: action).buttonStyle(.sandy(.link, wide: false))
    }

    // MARK: - الأذونات (وقت الحاجة فقط)

    private func allowNotifications() {
        Haptics.play(.selection)
        NotificationManager.shared.requestAuthorization()
        // لو الإذن محسوم من قبل ما بتطلع نافذة، فنحدّث الحالة بعد لحظة؛ ولو
        // طلعت، بنحدّث لما يرجع التطبيق نشط (onChange scenePhase).
        Task {
            try? await Task.sleep(for: .milliseconds(800))
            await refreshNotifStatus()
        }
    }

    func refreshNotifStatus() async {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .provisional, .ephemeral:
            notifStatus = .granted
        case .denied:
            notifStatus = .denied
        default:
            if notifStatus != .skipped { notifStatus = .idle }
        }
    }

    private func allowMic() {
        Haptics.play(.selection)
        Task {
            let granted = await AVAudioApplication.requestRecordPermission()
            micStatus = granted ? .granted : .denied
        }
    }

    func refreshMicStatus() {
        switch AVAudioApplication.shared.recordPermission {
        case .granted: micStatus = .granted
        case .denied:  micStatus = .denied
        default:       if micStatus != .skipped { micStatus = .idle }
        }
    }

    private func openSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }
}
