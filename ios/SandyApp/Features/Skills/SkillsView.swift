import SwiftUI

/// His skills notebook: each skill with its state and version, and his permission for a draft
/// to turn on by itself. Skills are written and changed by talk; here they are seen,
/// activated, paused, resumed, taken back to an older version and deleted.
struct SkillsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = SkillsStore()

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            Section {
                if store.skills.isEmpty && !store.loading {
                    Text(lang.s("skills.empty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.skills) { skill in
                    NavigationLink {
                        SkillDetailView(skillId: skill.id, store: store)
                    } label: {
                        row(skill)
                    }
                }
            }
            Section {
                Toggle(lang.s("skills.auto"), isOn: Binding(
                    get: { store.auto },
                    set: { on in Task { await store.setAuto(on, api: state.api) } }))
            } footer: {
                Text(lang.s("skills.autoNote"))
            }
        }
        .overlay { if store.loading && store.skills.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("skills.title"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .modifier(SkillsFollow(store: store))
    }

    private func row(_ skill: Skill) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(skill.name).font(Theme.Typography.headline).lineLimit(1)
            if !skill.description.isEmpty {
                Text(skill.description)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(2)
            }
            Text(SkillFormat.state(skill, lang))
                .font(Theme.Typography.caption)
                .foregroundColor(skill.status == Skill.active ? Theme.Colors.secondaryText
                                                               : Theme.Colors.tertiaryText)
        }
        .accessibilityElement(children: .combine)
    }
}

/// A change made anywhere else shows here: after a chat turn or a call (`sandyBlocksChanged`),
/// on the server's `{"sync": "skills"}` push, and back in the front.
struct SkillsFollow: ViewModifier {
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: SkillsStore

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandySkillsChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onChange(of: phase) { _, now in
                if now == .active { Task { await store.refresh(api: state.api) } }
            }
    }
}

enum SkillFormat {
    /// «شغّالة · النسخة ٢ · نجحت ٣ مرة · ١ خطوة ما بتعملها لحالها هون».
    @MainActor
    static func state(_ skill: Skill, _ lang: LanguageManager) -> String {
        var parts = [lang.s("skills.\(skill.status)"),
                     String(format: lang.s("skills.version"), number(skill.version))]
        if skill.successes > 0 {
            parts.append(String(format: lang.s("skills.successes"), number(skill.successes)))
        }
        if skill.blocked > 0 {
            parts.append(String(format: lang.s("skills.blocked"), number(skill.blocked)))
        }
        return parts.joined(separator: " · ")
    }

    static func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }

    static func date(_ date: Date) -> String {
        date.formatted(.dateTime.day().month().hour().minute().locale(AppLocale.current))
    }
}
