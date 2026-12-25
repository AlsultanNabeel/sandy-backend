import SwiftUI

/// Right after sign-in, before setup and the app: what of his goes to which AI service, and
/// his yes kept on the account (`AppState.giveConsent`), so nothing reaches them before he
/// agreed (App Store 5.1.2(i)). «Not now» signs him out: without the services there is no
/// Sandy to offer. A new version of what is sent (`users_store.AI_CONSENT_VERSION`) brings
/// him back here.
struct ConsentView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var saving = false
    @State private var error = ""

    var body: some View {
        ZStack {
            SandyBackground()

            VStack(spacing: 0) {
                LanguageToggle()
                    .frame(width: 110)
                    .padding(.top, Theme.Spacing.sm)

                ScrollView {
                    VStack(spacing: Theme.Spacing.lg) {
                        SandyAvatar(size: 64, mood: .happy)
                            .accessibilityHidden(true)
                        VStack(spacing: Theme.Spacing.sm) {
                            Text(lang.s("consent.title"))
                                .font(.system(.title, design: .rounded, weight: .bold))
                                .foregroundColor(Theme.Colors.primaryText)
                            Text(lang.s("consent.intro"))
                                .font(.body)
                                .foregroundColor(Theme.Colors.secondaryText)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .multilineTextAlignment(.center)

                        VStack(spacing: Theme.Spacing.md) {
                            row("text.bubble.fill", "chat", to: "consent.chatTo")
                            row("waveform", "voice", to: "consent.voiceTo")
                            row("brain.head.profile", "memory", to: nil)
                            row("globe", "web", to: "consent.webTo")
                        }

                        Text(lang.s("consent.promise"))
                            .font(.subheadline)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)

                        HStack(spacing: Theme.Spacing.lg) {
                            Link(lang.s("settings.privacy"), destination: AppLinks.privacyPolicy)
                            Link(lang.s("settings.terms"), destination: AppLinks.terms)
                        }
                        .font(.callout.weight(.semibold))
                        .tint(Theme.Colors.accent)
                    }
                    .padding(Theme.Spacing.lg)
                }
                .scrollBounceBehavior(.basedOnSize)

                bottomBar
            }
            .frame(maxWidth: 520)
            .frame(maxWidth: .infinity)
        }
        .dynamicTypeSize(...DynamicTypeSize.accessibility3)
    }

    /// One kind of data: what it is, why, and (on its own line) the services it goes to.
    private func row(_ icon: String, _ key: String, to servicesKey: String?) -> some View {
        HStack(alignment: .top, spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.accent)
                .frame(width: 42, height: 42)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                        .fill(Theme.Colors.accent.opacity(0.12)))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(lang.s("consent.\(key)Title"))
                    .font(.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                Text(lang.s("consent.\(key)Body"))
                    .font(.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
                if let servicesKey {
                    Text(lang.s(servicesKey))
                        .font(.footnote.weight(.semibold))
                        .foregroundColor(Theme.Colors.primaryText)
                        .environment(\.layoutDirection, .leftToRight)
                }
            }
            Spacer(minLength: 0)
        }
        .sandyCard()
        .accessibilityElement(children: .combine)
    }

    private var bottomBar: some View {
        VStack(spacing: Theme.Spacing.sm) {
            if !error.isEmpty {
                SandyNotice(error, kind: .gentleWarning)
            }
            SandyButton(title: lang.s("consent.agree"), isLoading: saving, fillWidth: true, action: agree)
            SandyButton(title: lang.s("consent.decline"), style: .secondary, fillWidth: true) {
                Haptics.play(.selection)
                state.signOut(keepingUnsent: true)
            }
            .disabled(saving)
            Text(lang.s("consent.declineNote"))
                .font(.caption)
                .foregroundColor(Theme.Colors.tertiaryText)
                .multilineTextAlignment(.center)
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .padding(.top, Theme.Spacing.sm)
        .padding(.bottom, Theme.Spacing.md)
    }

    private func agree() {
        guard !saving else { return }
        saving = true; error = ""
        Task {
            do {
                try await state.giveConsent()
                Haptics.play(.success)
            } catch {
                Haptics.play(.failure)
                self.error = lang.s("consent.failed")
            }
            saving = false
        }
    }
}
