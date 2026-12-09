import SwiftUI

/// The small line under a reply that started background work: «عم اشتغل عليها، الخطوة ٣» while it
/// runs, read again every `every` while it is on screen, and how it ended once it has. Its end
/// posts `sandyJobEnded`, so the chat fetches what Sandy wrote there with the result.
struct JobLine: View {
    static let every: Duration = .seconds(5)

    let id: String
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var phase
    @State private var job: BackgroundJob?

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            if job?.isRunning ?? true {
                ProgressView().controlSize(.mini)
            } else {
                Image(systemName: job?.status == BackgroundJob.done ? "checkmark.circle" : "xmark.circle")
            }
            Text(JobLine.text(job, lang: lang))
                .lineLimit(2)
        }
        .font(Theme.Typography.caption)
        .foregroundColor(Theme.Colors.secondaryText)
        .accessibilityElement(children: .combine)
        .task(id: id) { await follow() }
    }

    private func follow() async {
        while !Task.isCancelled {
            if phase == .active, let now = try? await state.api.backgroundJob(id: id) {
                job = now
                // Told: what Sandy wrote with its result is in the conversation now.
                if now.settled {
                    NotificationCenter.default.post(name: .sandyJobEnded, object: nil)
                    return
                }
            }
            try? await Task.sleep(for: Self.every)
        }
    }

    /// What the line says for the job as last read (nil: not read yet).
    @MainActor
    static func text(_ job: BackgroundJob?, lang: LanguageManager) -> String {
        guard let job else { return lang.s("chat.job.running") }
        switch job.status {
        case BackgroundJob.done: return lang.s("chat.job.done")
        case BackgroundJob.failed: return lang.s("chat.job.failed")
        case BackgroundJob.stopped: return lang.s("chat.job.stopped")
        default:
            guard job.steps > 0 else { return lang.s("chat.job.running") }
            return String(format: lang.s("chat.job.step"), job.steps.formatted(.number.locale(AppLocale.current)))
        }
    }
}

extension Notification.Name {
    /// Background work started from the chat ended: the conversation fetches its result.
    static let sandyJobEnded = Notification.Name("sandyJobEnded")
}
