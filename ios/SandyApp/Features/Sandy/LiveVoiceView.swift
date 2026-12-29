import SwiftUI

/// شاشة المكالمة الصوتية الحيّة مع ساندي — جيميني لايف الحقيقي (صوت لصوت لحظي،
/// زي الروبوت/الويب). تحكي وهي تسمع، تردّ بصوتها الفعلي، والنور اللي
/// بيطلع منها بيمشي على صوتها. بدون كيبورد وبدون نص.
///
/// كل الصوت بـ `GeminiLiveManager`: ويب-سوكت `/voice` ← بثّ المايك ← ردّها اللحظي.
struct LiveVoiceView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    @ObservedObject private var live = GeminiLiveManager.shared
    @ObservedObject private var robotVoice = RobotVoice.shared

    var body: some View {
        ZStack {
            SandyBackground()

            VStack(spacing: Theme.Spacing.xl) {
                HStack {
                    // Closing the screen keeps the call; the bar over the tabs brings it back.
                    Button { dismiss() } label: {
                        Image(systemName: "chevron.down")
                            .scaledFont(18, weight: .semibold)
                            .foregroundColor(Theme.Colors.secondaryText)
                            .padding(10)
                    }
                    .accessibilityLabel(lang.s("chat.liveMinimize"))
                    Spacer()
                    // His «reply on the robot» switch: from her next turn, her voice is the robot's.
                    RobotVoiceButton()
                }
                Spacer()
                sandy
                statusLabel
                captions
                Spacer()
                HStack(spacing: Theme.Spacing.lg) {
                    muteButton
                    endButton
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .task { await RobotVoice.shared.pull(api: state.api) }
        // She hung up when he asked, her goodbye played: the screen goes, nothing dials again.
        .onChange(of: live.saidGoodbye) { _, gone in if gone { dismiss() } }
        .onAppear {
            if !live.inCall { live.start(baseURL: state.api.baseURL, token: state.api.token ?? "") }
        }
    }

    // MARK: - Her, in her home

    private var sandy: some View {
        SandyFigure(size: 320, look: .home, mood: mood, play: live.scene, loudness: { live.loudness })
            .clipShape(RoundedRectangle(cornerRadius: 36, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 36, style: .continuous)
                .stroke(Theme.Colors.hairline, lineWidth: 1))
    }

    /// What she does now: she listens, works on it, or talks.
    private var mood: String {
        if live.permissionDenied || !live.errorText.isEmpty { return "worried" }
        switch live.phase {
        case .idle, .connecting: return "hopeful"
        case .listening where live.working: return "thinking"
        case .listening: return live.moodAfter ?? (live.muted ? "idle" : "listening")
        case .speaking: return "speaking"
        }
    }

    // MARK: - جملة الحالة

    private var statusLabel: some View {
        Text(statusText)
            .font(Theme.Typography.title)
            .foregroundColor(Theme.Colors.primaryText)
            .multilineTextAlignment(.center)
            .animation(Animation.easeInOut(duration: 0.2).reduced, value: live.phase)
            .animation(Animation.easeInOut(duration: 0.2).reduced, value: live.listeningMode)
            .animation(Animation.easeInOut(duration: 0.2).reduced, value: live.working)
            .animation(Animation.easeInOut(duration: 0.2).reduced, value: live.workingLine)
            .onChange(of: live.workingLine) { _, line in Announce.say(line) }
    }

    // MARK: - تلميح / خطأ

    @ViewBuilder
    private var captions: some View {
        VStack(spacing: Theme.Spacing.md) {
            if live.permissionDenied {
                PermissionCard(kind: .mic)
                    .task { await Permissions.shared.refresh() }
            } else if !live.errorText.isEmpty {
                Text(live.errorText)
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.warn)
                    .multilineTextAlignment(.center)
            } else if live.listeningMode {
                listeningPanel
            } else if robotVoice.onCall || (robotVoice.on && !robotVoice.why.isEmpty) {
                Label(lang.s(robotVoice.onCall ? "chat.robotVoice.call" : "chat.robotVoice.\(robotVoice.why)"),
                      systemImage: robotVoice.onCall ? "hifispeaker.fill" : "hifispeaker.slash")
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .multilineTextAlignment(.center)
            } else if live.phase == .idle || live.phase == .connecting {
                Text(lang.s("chat.liveHint"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .multilineTextAlignment(.center)
            }
        }
        .frame(minHeight: 80)
        .padding(.horizontal, Theme.Spacing.lg)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: live.phase)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: live.errorText)
    }

    // MARK: - وضع الاستماع

    /// A steady white dot (the robot's light while what is said leaves the device), the time
    /// listened, and «done».
    private var listeningPanel: some View {
        VStack(spacing: Theme.Spacing.md) {
            HStack(spacing: Theme.Spacing.sm) {
                Circle().fill(Color.white).frame(width: 10, height: 10)
                if let since = live.listeningSince {
                    Text(timerInterval: since...since.addingTimeInterval(6 * 3600), countsDown: false)
                        .monospacedDigit()
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            }
            Button { live.endListening() } label: {
                Text(lang.s("chat.liveListenDone"))
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onFill)
                    .padding(.vertical, Theme.Spacing.sm)
                    .padding(.horizontal, Theme.Spacing.xl)
                    .background(Theme.Colors.accent)
                    .clipShape(Capsule())
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: - زر الكتم

    private var muteButton: some View {
        Button { live.muted.toggle() } label: {
            Image(systemName: live.muted ? "mic.slash.fill" : "mic.fill")
                .scaledFont(18, weight: .semibold)
                .foregroundColor(live.muted ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                .frame(width: 52, height: 52)
                .background(Circle().fill(live.muted ? Theme.Colors.accent : Theme.Colors.surface))
                .overlay(Circle().stroke(Theme.Colors.border, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(!live.inCall)
        .accessibilityLabel(lang.s(live.muted ? "chat.liveUnmute" : "chat.liveMute"))
    }

    // MARK: - زر الإنهاء

    private var endButton: some View {
        Button {
            live.stop()
            dismiss()
        } label: {
            HStack(spacing: Theme.Spacing.sm) {
                Image(systemName: "phone.down.fill")
                Text(lang.s("chat.liveEnd"))
                    .font(Theme.Typography.button)
            }
            .foregroundColor(Theme.Colors.onFill)
            .padding(.vertical, Theme.Spacing.md)
            .padding(.horizontal, Theme.Spacing.xl)
            .background(Theme.Colors.danger)
            .clipShape(Capsule())
            .shadow(color: Theme.Colors.danger.opacity(0.5),
                    radius: 12, x: 0, y: 4)
        }
        .buttonStyle(.plain)
    }

    // MARK: - اشتقاقات الطور

    private var statusText: String {
        if live.listeningMode, live.phase != .idle { return lang.s("chat.liveListenMode") }
        switch live.phase {
        case .idle, .connecting: return lang.s("chat.liveConnecting")
        case .listening:
            if live.muted, !live.working { return lang.s("chat.liveMuted") }
            guard live.working else { return lang.s("chat.liveListening") }
            return live.workingLine.isEmpty ? lang.s("chat.liveThinking") : live.workingLine
        case .speaking:          return lang.s("chat.liveSpeaking")
        }
    }
}

/// The call going on while its screen is closed: tap to go back to it, or hang up.
struct CallBar: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var live: GeminiLiveManager
    let open: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: live.phase == .speaking ? "waveform" : "phone.fill")
                .symbolEffect(.variableColor.iterative, isActive: live.phase == .speaking)
                .foregroundColor(Theme.Colors.onFill)
            Text(lang.s("chat.liveBar"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.onFill)
            Spacer(minLength: 0)
            Button { live.muted.toggle() } label: {
                Image(systemName: live.muted ? "mic.slash.fill" : "mic.fill")
                    .foregroundColor(Theme.Colors.onFill)
                    .padding(8)
                    .background(Circle().fill(Color.white.opacity(live.muted ? 0.35 : 0.15)))
            }
            .accessibilityLabel(lang.s(live.muted ? "chat.liveUnmute" : "chat.liveMute"))
            Button { live.stop() } label: {
                Image(systemName: "phone.down.fill")
                    .foregroundColor(Theme.Colors.onFill)
                    .padding(8)
                    .background(Circle().fill(Theme.Colors.danger))
            }
            .accessibilityLabel(lang.s("chat.liveEnd"))
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, 8)
        .background(Capsule().fill(Theme.Colors.success.opacity(0.92)))
        .contentShape(Capsule())
        .onTapGesture(perform: open)
        .padding(.horizontal, Theme.Spacing.lg)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}
