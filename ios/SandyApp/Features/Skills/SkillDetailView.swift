import SwiftUI

/// One skill whole: its words (each step with its tool, and the ones she won't do on her own
/// here), activate, pause or resume, delete, and its versions, each one readable and one tap
/// from going back to it. The words are changed by talk.
struct SkillDetailView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let skillId: String
    @ObservedObject var store: SkillsStore

    private var detail: SkillDetail? { store.opened?.skill.id == skillId ? store.opened : nil }

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if let detail {
                QuietNote(SkillFormat.state(detail.skill, lang))
                if let used = detail.skill.lastUsed {
                    QuietNote(String(format: lang.s("skills.lastUsed"), SkillFormat.date(used)))
                }
                SkillWordsSections(words: detail.words)
                SandySection(lang.s("skills.versions")) {
                    CardRows(detail.versions, icons: false) { v in
                        SandyListLink {
                            SkillVersionView(skillId: skillId, version: v,
                                             current: v.version == detail.skill.version, store: store)
                        } label: {
                            VersionRow(version: v, current: v.version == detail.skill.version)
                        }
                    }
                }
                VStack(spacing: Theme.Spacing.xs) {
                    actions(detail.skill)
                    QuietNote(lang.s("skills.editByTalk"))
                }
                .padding(.top, Theme.Spacing.lg)
            }
        }
        .overlay { if store.loading && detail == nil { LoadingDots() } }
        .navigationTitle(detail?.skill.name ?? lang.s("skills.title"))
        .task { await store.open(skillId, api: state.api) }
        .pullToRefresh { await store.open(skillId, api: state.api) }
    }

    @ViewBuilder
    private func actions(_ skill: Skill) -> some View {
        switch skill.status {
        case Skill.draft:
            SandyButton(title: lang.s("skills.activate")) { Task { await store.activate(skill.id, api: state.api) } }
        case Skill.paused:
            SandyButton(title: lang.s("skills.resume")) {
                Task { await store.setPaused(false, id: skill.id, api: state.api) }
            }
        default:
            SandyButton(title: lang.s("skills.pause"), weight: .second) {
                Task { await store.setPaused(true, id: skill.id, api: state.api) }
            }
        }
        // At once, with «تراجع» on the bar (`SkillsStore.remove`).
        Button(lang.s("skills.remove")) {
            store.remove(skill, api: state.api)
            dismiss()
        }
        .buttonStyle(.sandyLink)
    }
}

/// A version's words: what it does, when, the steps, the pitfalls and the check.
private struct SkillWordsSections: View {
    @EnvironmentObject var lang: LanguageManager
    let words: SkillWords

    var body: some View {
        if !words.description.isEmpty || !words.whenToUse.isEmpty {
            SandyCard(icons: false) {
                if !words.description.isEmpty {
                    SandyRow(title: words.description, detail: lang.s("skills.description"))
                }
                if !words.whenToUse.isEmpty { SandyRow(title: words.whenToUse, detail: lang.s("skills.whenToUse")) }
            }
        }
        CardGroup(title: lang.s("skills.steps")) {
            ForEach(Array(words.steps.enumerated()), id: \.offset) { i, step in
                HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.gap) {
                    Text(SkillFormat.number(i + 1))
                        .font(Theme.Typography.strong)
                        .foregroundColor(Theme.Colors.ice)
                        .frame(minWidth: SandyCardLine.icon)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(step.text).textSelection(.enabled)
                        if !step.toolSaid.isEmpty { QuietNote(step.toolSaid) }
                        if step.blocked {
                            Label(lang.s("skills.stepBlocked"), systemImage: "hand.raised")
                                .font(Theme.Typography.quiet)
                                .foregroundColor(Theme.Colors.warning)
                        }
                    }
                }
                .padding(.vertical, Theme.Spacing.gap)
            }
        }
        .padding(.top, Theme.Spacing.lg)
        lines("skills.pitfalls", words.pitfalls)
        lines("skills.check", words.check.isEmpty ? [] : [words.check])
    }

    @ViewBuilder private func lines(_ title: String, _ lines: [String]) -> some View {
        if !lines.isEmpty {
            CardGroup(title: lang.s(title), icons: false) {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in SandyRow(title: line) }
            }
            .padding(.top, Theme.Spacing.lg)
        }
    }
}

/// «النسخة ٢ · تعديل · ٦ ديس ١٠:٠٠ · الحالية».
private struct VersionRow: View {
    @EnvironmentObject var lang: LanguageManager
    let version: SkillVersion
    let current: Bool

    var body: some View {
        SandyRow(title: String(format: lang.s("skills.version"), SkillFormat.number(version.version)), detail: detail,
                 value: current ? lang.s("skills.current") : nil)
    }

    private var detail: String {
        var parts: [String] = []
        switch version.reason {
        case "restore":
            parts.append(String(format: lang.s("skills.reasonRestore"),
                                SkillFormat.number(version.restoredFrom ?? 0)))
        case "edit": parts.append(lang.s("skills.reasonEdit"))
        default: parts.append(lang.s("skills.reasonNew"))
        }
        if version.author == "screen" { parts.append(lang.s("skills.byScreen")) }
        if let date = version.date { parts.append(SkillFormat.date(date)) }
        return parts.joined(separator: " · ")
    }
}

/// An older version, read only, and going back to it after his yes.
private struct SkillVersionView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let skillId: String
    let version: SkillVersion
    let current: Bool
    @ObservedObject var store: SkillsStore
    @State private var words: SkillWords?
    @State private var confirmRollback = false

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if let words { SkillWordsSections(words: words) }
            if !current {
                VStack {
                    Button(lang.s("skills.rollback")) { confirmRollback = true }
                        .buttonStyle(.sandySecond)
                        .confirmationDialog(
                            String(format: lang.s("skills.rollbackAsk"), SkillFormat.number(version.version)),
                            isPresented: $confirmRollback, titleVisibility: .visible) {
                            Button(lang.s("skills.rollback")) {
                                Task {
                                    await store.rollback(skillId, to: version.version, api: state.api)
                                    if store.notice.isEmpty { dismiss() }
                                }
                            }
                        }
                }
            }
        }
        .overlay { if words == nil && store.notice.isEmpty { LoadingDots() } }
        .navigationTitle(String(format: lang.s("skills.version"), SkillFormat.number(version.version)))
        .task { words = await store.words(skillId, version: version.version, api: state.api) }
    }
}
