import SwiftUI

/// شاشة المكالمة الصوتية الحيّة مع ساندي — جيميني لايف الحقيقي (صوت لصوت لحظي،
/// زي الروبوت/الويب). تحكي وهي تسمع، تردّ بصوتها الفعلي، والنور اللي
/// بيطلع منها وتوهج حافة الشاشة بيمشوا على صوتها. بدون كيبورد وبدون نص.
///
/// كل الصوت بـ `GeminiLiveManager`: ويب-سوكت `/voice` ← بثّ المايك ← ردّها اللحظي.
struct LiveVoiceView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    @ObservedObject private var live = GeminiLiveManager.shared
    @ObservedObject private var robotVoice = RobotVoice.shared

    var body: some View {
        VStack(spacing: 0) {
            SandyScene(mood: mood, play: live.scene, height: 340, loudness: { live.loudness })
            statusLabel
            captions
            Spacer(minLength: Theme.Spacing.md)
            controls
        }
        .overlay(alignment: .topLeading) {
            // Closing the screen keeps the call; the bar over the tabs brings it back.
            Button { dismiss() } label: { Image(systemName: "chevron.down").cornerButton() }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("chat.liveMinimize"))
                .padding(Theme.Spacing.md)
        }
        .padding(.bottom, Theme.Spacing.lg)
        .background(SandyBackground())
        .task { await RobotVoice.shared.pull(api: state.api) }
        // She hung up when he asked, her goodbye played: the screen goes, nothing dials again.
        .onChange(of: live.saidGoodbye) { _, gone in if gone { dismiss() } }
        .onAppear {
            if !live.inCall { live.start(baseURL: state.api.baseURL, token: state.api.token ?? "") }
        }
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
            .font(Theme.Typography.heading)
            .foregroundColor(Theme.Colors.eye)
            .multilineTextAlignment(.center)
            .contentTransition(.opacity)
            .padding(.horizontal, Theme.Spacing.lg)
            .animation(Animation.sandy.reduced, value: statusText)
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
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.warning)
                    .multilineTextAlignment(.center)
            } else if live.listeningMode {
                listeningPanel
            } else if robotVoice.onCall || (robotVoice.on && !robotVoice.why.isEmpty) {
                Label(lang.s(robotVoice.onCall ? "chat.robotVoice.call" : "chat.robotVoice.\(robotVoice.why)"),
                      systemImage: robotVoice.onCall ? "hifispeaker" : "hifispeaker.slash")
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.quiet)
                    .multilineTextAlignment(.center)
            } else if live.phase == .idle || live.phase == .connecting {
                Text(lang.s("chat.liveHint"))
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.quiet)
                    .multilineTextAlignment(.center)
            }
        }
        .frame(minHeight: 80)
        .padding(.horizontal, Theme.Spacing.lg)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: live.phase)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: live.errorText)
    }

    // MARK: - وضع الاستماع

    /// The time listened, and «done»; the light round the screen is white while she does.
    private var listeningPanel: some View {
        VStack(spacing: Theme.Spacing.md) {
            if let since = live.listeningSince {
                Text(timerInterval: since...since.addingTimeInterval(6 * 3600), countsDown: false)
                    .monospacedDigit()
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.quiet)
            }
            SandyButton(title: lang.s("chat.liveListenDone"), wide: false) { live.endListening() }
        }
    }

    // MARK: - الأزرار

    /// Mute, hang up, and his «reply on the robot» switch: from her next turn, her voice is the robot's.
    private var controls: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            Button { live.muted.toggle() } label: {
                CallControl(icon: live.muted ? "mic.slash" : "mic",
                            title: lang.s(live.muted ? "chat.liveUnmute" : "chat.liveMute"), on: live.muted)
            }
            .disabled(!live.inCall)
            Button {
                live.stop()
                dismiss()
            } label: { CallControl(icon: "phone.down", title: lang.s("chat.liveEnd"), on: false, large: true) }
            Button { Task { await robotVoice.toggle(api: state.api) } } label: {
                CallControl(icon: "hifispeaker", title: lang.s("chat.liveOnRobot"), on: robotVoice.on)
            }
            .disabled(robotVoice.saving)
            .accessibilityLabel(lang.s(robotVoice.on ? "chat.robotVoice.turnOff" : "chat.robotVoice.turnOn"))
        }
        .buttonStyle(PressScale())
        .padding(.horizontal, Theme.Spacing.lg)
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

/// A round button of the call and what it does under it.
private struct CallControl: View {
    let icon: String
    let title: String
    let on: Bool
    var large = false

    var body: some View {
        let side: CGFloat = large ? 72 : 60
        VStack(spacing: Theme.Spacing.sm) {
            Image(systemName: icon)
                .symbol(large ? 28 : 22)
                .foregroundColor(on ? Theme.Colors.eye : Theme.Colors.ice)
                .frame(width: side, height: side)
                .background(Circle().fill(on ? Theme.Colors.body : Theme.Colors.surface2))
                .frame(height: 72)
            Text(verbatim: title)
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.text)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .contentShape(Rectangle())
    }
}

/// The call going on while its screen is closed: tap to go back to it, or hang up.
struct CallBar: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var live: GeminiLiveManager
    /// Which bar it is, for the call's screen to open out of.
    let place: String

    var body: some View {
        PlayingBar(icon: live.phase == .speaking ? "waveform" : "phone", title: lang.s("chat.liveBar")) {
            Button { live.muted.toggle() } label: {
                Image(systemName: live.muted ? "mic.slash" : "mic").roundButton(live.muted)
            }
            .accessibilityLabel(lang.s(live.muted ? "chat.liveUnmute" : "chat.liveMute"))
            Button { live.stop() } label: { Image(systemName: "phone.down").roundButton() }
                .accessibilityLabel(lang.s("chat.liveEnd"))
        }
        .contentShape(Capsule())
        .onTapGesture { CallScreen.shared.open(from: place) }
        .callSource(place)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}

/// What goes on while he does something else (a call, the radio), over the tabs: its name, a line
/// under it, and its two round buttons.
struct PlayingBar<Buttons: View>: View {
    let icon: String
    let title: String
    var line: String?
    @ViewBuilder let buttons: () -> Buttons

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            Image(systemName: icon)
                .symbol(Theme.Icon.md)
                .symbolEffect(.variableColor.iterative, isActive: icon == "waveform")
                .foregroundColor(Theme.Colors.ice)
                .frame(width: 28)
            VStack(alignment: .leading, spacing: 0) {
                Text(title).font(Theme.Typography.label).foregroundColor(Theme.Colors.eye).lineLimit(1)
                if let line {
                    Text(line).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet).lineLimit(1)
                }
            }
            Spacer(minLength: 0)
            buttons().buttonStyle(PressScale())
        }
        .padding(.leading, Theme.Spacing.md)
        .padding([.trailing, .vertical], Theme.Spacing.xs)
        .cardSurface(corner: Theme.Corner.round)
        .padding(.horizontal, Theme.Spacing.lg)
    }
}
