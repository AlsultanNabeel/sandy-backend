import SwiftUI

/// The card under a reply that started background work: what she is working on, her live line
/// and the step she is at while it runs (the server gives no total, so the step alone), her face
/// working; then the same card says how it ended, and the result she wrote is brought right under
/// it (`ChatStore.refresh(endedJob:)`) instead of landing somewhere below. Read again every `every`
/// while on screen; its end posts `sandyJobEnded` with its id.
struct JobCard: View {
    static let every: Duration = .seconds(5)

    let id: String
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var phase
    @State private var job: BackgroundJob?

    private var running: Bool { job?.isRunning ?? true }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
        HStack(alignment: .center, spacing: Theme.Spacing.sm) {
            ZStack {
                if running {
                    SandyAvatar(size: 30, mood: .soft)
                        .transition(.scale.combined(with: .opacity))
                } else {
                    Image(systemName: job?.status == BackgroundJob.done ? "checkmark.circle.fill" : "xmark.circle.fill")
                        .scaledFont(22, weight: .semibold)
                        .foregroundColor(job?.status == BackgroundJob.done ? Theme.Colors.success : Theme.Colors.warn)
                        .transition(.scale.combined(with: .opacity))
                }
            }
            .frame(width: 32, height: 32)
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                if let title = job?.title, !title.isEmpty {
                    Text(verbatim: title)
                        .font(Theme.Typography.callout.weight(.semibold))
                        .foregroundColor(Theme.Colors.primaryText)
                        .lineLimit(2)
                }
                HStack(spacing: Theme.Spacing.xs) {
                    if running { LoadingDots() }
                    Text(JobCard.text(job, lang: lang))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .lineLimit(2)
                        .contentTransition(.numericText())
                }
            }
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.sm)
        .frame(minHeight: 44)
        .background(Theme.Colors.card, in: shape)
        .overlay(shape.stroke(Theme.Colors.hairline, lineWidth: 1))
        .animation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced, value: job)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.updatesFrequently)
        .task(id: id) { await follow() }
    }

    private func follow() async {
        while !Task.isCancelled {
            if phase == .active, let now = try? await state.api.backgroundJob(id: id) {
                if now.status != job?.status, !now.isRunning {
                    Haptics.play(now.status == BackgroundJob.done ? .success : .failure)
                }
                job = now
                // Told: what Sandy wrote with its result is in the conversation now.
                if now.settled {
                    NotificationCenter.default.post(name: .sandyJobEnded, object: id)
                    return
                }
            }
            try? await Task.sleep(for: Self.every)
        }
    }

    /// What the card says for the job as last read (nil: not read yet): her live line and the
    /// step while it runs, how it ended after.
    @MainActor
    static func text(_ job: BackgroundJob?, lang: LanguageManager) -> String {
        guard let job else { return lang.s("chat.job.running") }
        switch job.status {
        case BackgroundJob.done: return lang.s("chat.job.done")
        case BackgroundJob.failed: return lang.s("chat.job.failed")
        case BackgroundJob.stopped: return lang.s("chat.job.stopped")
        default:
            let doing = job.line.isEmpty ? lang.s("chat.job.running") : job.line
            guard job.steps > 0 else { return doing }
            return doing + lang.s("common.listSeparator")
                + String(format: lang.s("chat.job.step"), job.steps.formatted(.number.locale(AppLocale.current)))
        }
    }
}

extension Notification.Name {
    /// Background work started from the chat ended (its id as the object): the conversation
    /// fetches its result and puts it under the job's card.
    static let sandyJobEnded = Notification.Name("sandyJobEnded")
}
