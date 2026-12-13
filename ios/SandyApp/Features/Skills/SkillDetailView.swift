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
    @State private var confirmRemove = false

    private var detail: SkillDetail? { store.opened?.skill.id == skillId ? store.opened : nil }

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if let detail {
                Section {
                    Text(SkillFormat.state(detail.skill, lang))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                    if let used = detail.skill.lastUsed {
                        Text(String(format: lang.s("skills.lastUsed"), SkillFormat.date(used)))
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.tertiaryText)
                    }
                    actions(detail.skill)
                } footer: {
                    Text(lang.s("skills.editByTalk"))
                }
                SkillWordsSections(words: detail.words)
                Section(lang.s("skills.versions")) {
                    ForEach(detail.versions) { v in
                        NavigationLink {
                            SkillVersionView(skillId: skillId, version: v,
                                             current: v.version == detail.skill.version, store: store)
                        } label: {
                            VersionRow(version: v, current: v.version == detail.skill.version)
                        }
                    }
                }
            }
        }
        .overlay { if store.loading && detail == nil { ProgressView() } }
        .navigationTitle(detail?.skill.name ?? lang.s("skills.title"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await store.open(skillId, api: state.api) }
        .pullToRefresh { await store.open(skillId, api: state.api) }
    }

    @ViewBuilder
    private func actions(_ skill: Skill) -> some View {
        switch skill.status {
        case Skill.draft:
            Button(lang.s("skills.activate")) { Task { await store.activate(skill.id, api: state.api) } }
        case Skill.paused:
            Button(lang.s("skills.resume")) {
                Task { await store.setPaused(false, id: skill.id, api: state.api) }
            }
        default:
            Button(lang.s("skills.pause")) {
                Task { await store.setPaused(true, id: skill.id, api: state.api) }
            }
        }
        Button(lang.s("skills.remove"), role: .destructive) { confirmRemove = true }
            .confirmationDialog(lang.s("skills.removeAsk"), isPresented: $confirmRemove,
                                titleVisibility: .visible) {
                Button(lang.s("skills.remove"), role: .destructive) {
                    Task { if await store.remove(skill.id, api: state.api) { dismiss() } }
                }
            }
    }
}

/// A version's words: what it does, when, the steps, the pitfalls and the check.
private struct SkillWordsSections: View {
    @EnvironmentObject var lang: LanguageManager
    let words: SkillWords

    var body: some View {
        Section {
            if !words.description.isEmpty {
                LabeledContent(lang.s("skills.description"), value: words.description)
            }
            if !words.whenToUse.isEmpty {
                LabeledContent(lang.s("skills.whenToUse"), value: words.whenToUse)
            }
        }
        Section(lang.s("skills.steps")) {
            ForEach(Array(words.steps.enumerated()), id: \.offset) { i, step in
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(SkillFormat.number(i + 1)). \(step.text)")
                        .font(Theme.Typography.body)
                        .textSelection(.enabled)
                    if !step.toolSaid.isEmpty {
                        Text(step.toolSaid)
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.secondaryText)
                    }
                    if step.blocked {
                        Label(lang.s("skills.stepBlocked"), systemImage: "hand.raised.fill")
                            .font(Theme.Typography.caption)
                            .foregroundColor(.orange)
                    }
                }
            }
        }
        if !words.pitfalls.isEmpty {
            Section(lang.s("skills.pitfalls")) {
                ForEach(Array(words.pitfalls.enumerated()), id: \.offset) { _, p in Text(p) }
            }
        }
        if !words.check.isEmpty {
            Section(lang.s("skills.check")) { Text(words.check) }
        }
    }
}

/// «النسخة ٢ · تعديل · ٦ ديس ١٠:٠٠ · الحالية».
private struct VersionRow: View {
    @EnvironmentObject var lang: LanguageManager
    let version: SkillVersion
    let current: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(String(format: lang.s("skills.version"), SkillFormat.number(version.version))
                 + (current ? " · " + lang.s("skills.current") : ""))
                .font(Theme.Typography.headline)
            Text(detail).font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
        }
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
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if let words { SkillWordsSections(words: words) }
            if !current {
                Section {
                    Button(lang.s("skills.rollback")) { confirmRollback = true }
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
        .overlay { if words == nil && store.notice.isEmpty { ProgressView() } }
        .navigationTitle(String(format: lang.s("skills.version"), SkillFormat.number(version.version)))
        .navigationBarTitleDisplayMode(.inline)
        .task { words = await store.words(skillId, version: version.version, api: state.api) }
    }
}
