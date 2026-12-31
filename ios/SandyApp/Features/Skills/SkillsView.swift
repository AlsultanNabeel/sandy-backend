import SwiftUI

/// His skills notebook: each skill with its state and version, and his permission for a draft
/// to turn on by itself. Skills are written and changed by talk; here they are seen,
/// activated, paused, resumed, taken back to an older version and deleted.
struct SkillsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = SkillsStore()

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if store.skills.isEmpty && !store.loading {
                EmptyStage(line: lang.s("skills.empty"))
            }
            CardRows(store.skills) { skill in
                SandyListLink {
                    SkillDetailView(skillId: skill.id, store: store)
                } label: {
                    row(skill)
                }
            }
            CardGroup(title: "", note: lang.s("skills.autoNote"), icons: false) {
                Toggle(isOn: Binding(
                    get: { store.auto },
                    set: { on in Task { await store.setAuto(on, api: state.api) } })) {
                    SandyRow(title: lang.s("skills.auto"))
                }
            }
            .padding(.top, Theme.Spacing.md)
        }
        .overlay { if store.loading && store.skills.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("skills.title"))
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
        .modifier(SkillsFollow(store: store))
    }

    private func row(_ skill: Skill) -> some View {
        SandyRow(icon: "book", title: skill.name,
                 detail: [skill.description, SkillFormat.state(skill, lang)].filter { !$0.isEmpty }
                     .joined(separator: "\n"),
                 dimmed: skill.status != Skill.active)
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
            parts.append(lang.n("skills.successes", skill.successes))
        }
        if skill.blocked > 0 {
            parts.append(lang.n("skills.blocked", skill.blocked))
        }
        return parts.joined(separator: " · ")
    }

    static func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }

    static func date(_ date: Date) -> String {
        date.formatted(.dateTime.day().month().hour().minute().locale(AppLocale.current))
    }
}
