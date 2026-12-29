import SwiftUI
import UIKit
import AVFAudio
import UserNotifications

extension OnboardingView {
    // ٤ — الأذونات
    var permissionsPage: some View {
        pageScroll {
            SandyAvatar(size: 88, mood: "hopeful")
                .accessibilityHidden(true)
            header("onboarding.permsTitle", "onboarding.permsBody")
            VStack(spacing: Theme.Spacing.md) {
                permissionCard(PermissionText(icon: "bell.badge.fill",
                                              title: lang.s("onboarding.notifTitle"),
                                              body: lang.s("onboarding.notifBody")),
                               status: notifStatus,
                               allow: allowNotifications,
                               notNow: { notifStatus = .skipped; Haptics.play(.selection) })
                permissionCard(PermissionText(icon: "mic.fill",
                                              title: lang.s("onboarding.micTitle"),
                                              body: lang.s("onboarding.micBody")),
                               status: micStatus,
                               allow: allowMic,
                               notNow: { micStatus = .skipped; Haptics.play(.selection) })
            }
            if !error.isEmpty {
                SandyNotice(error, kind: .gentleWarning)
            }
        }
    }

    /// What a permission card says: its symbol, its title and why the app asks.
    private struct PermissionText {
        let icon: String
        let title: String
        let body: String
    }

    private func permissionCard(_ text: PermissionText,
                                status: PermissionState,
                                allow: @escaping () -> Void,
                                notNow: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            HStack(alignment: .top, spacing: Theme.Spacing.md) {
                iconBadge(text.icon)
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(text.title)
                        .font(.headline)
                        .foregroundColor(Theme.Colors.primaryText)
                    Text(text.body)
                        .font(.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)

            switch status {
            case .idle:
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Theme.Spacing.sm) {
                        SandyButton(title: lang.s("onboarding.allow"), fillWidth: true, action: allow)
                        SandyButton(title: lang.s("onboarding.notNow"), style: .secondary,
                                    fillWidth: true, action: notNow)
                    }
                    VStack(spacing: Theme.Spacing.sm) {
                        SandyButton(title: lang.s("onboarding.allow"), fillWidth: true, action: allow)
                        SandyButton(title: lang.s("onboarding.notNow"), style: .secondary,
                                    fillWidth: true, action: notNow)
                    }
                }
            case .granted:
                statusLabel("checkmark.circle.fill", lang.s("onboarding.granted"), Theme.Colors.success)
            case .denied:
                HStack {
                    statusLabel("xmark.circle", lang.s("onboarding.denied"), Theme.Colors.warn)
                    Spacer(minLength: Theme.Spacing.sm)
                    textAction(lang.s("onboarding.openSettings"), action: openSettings)
                }
            case .skipped:
                HStack {
                    statusLabel("clock", lang.s("onboarding.later"), Theme.Colors.tertiaryText)
                    Spacer(minLength: Theme.Spacing.sm)
                    textAction(lang.s("onboarding.allow"), action: allow)
                }
            }
        }
        .sandyCard(status == .granted ? .info : .secondary)
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: status)
    }

    private func statusLabel(_ icon: String, _ text: String, _ color: Color) -> some View {
        Label(text, systemImage: icon)
            .font(.callout.weight(.semibold))
            .foregroundColor(color)
    }

    private func textAction(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.callout.weight(.semibold))
                .foregroundColor(Theme.Colors.accent)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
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
