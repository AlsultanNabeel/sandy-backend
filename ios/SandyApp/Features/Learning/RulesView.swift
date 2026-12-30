import SwiftUI

/// His rules: the words Sandy goes by in every reply. Kept by talk on his yes («قصّري», «no
/// emojis»); here each is read, paused or brought back, its words changed, added with «+», or
/// removed with a swipe, with «تراجع» on the bar.
struct RulesView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = RulesStore()
    @State private var editing: RuleSheet?

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            Section {
                if store.rules.isEmpty && !store.loading {
                    EmptyStage(line: lang.s("learning.rulesEmpty"))
                }
                ForEach(store.rules) { rule in
                    row(rule)
                        .contentShape(Rectangle())
                        .onTapGesture { editing = .edit(rule) }
                        .swipeActions(edge: .trailing) {
                            Button(lang.s("learning.remove"), role: .destructive) { store.remove(rule, api: state.api) }
                        }
                }
                if !store.rules.isEmpty {
                    QuietNote(String(format: lang.s("learning.rulesCount"), number(store.rules.count),
                                number(store.max)))
                }
            }
        }
        .overlay { if store.loading && store.rules.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("learning.rulesTitle"))
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { editing = .add } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("learning.add"))
            }
        }
        .smallSheet(item: $editing) { sheet, close in
            RuleCard(sheet: sheet, store: store, dismiss: close)
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func row(_ rule: LearnedRule) -> some View {
        SandyRow(title: rule.text,
                 detail: rule.date?.formatted(.dateTime.day().month().year().locale(AppLocale.current)),
                 dimmed: rule.paused) {
            Toggle(lang.s("learning.on"), isOn: Binding(
                get: { !rule.paused },
                set: { on in Task { await store.setPaused(!on, id: rule.id, api: state.api) } }))
                .labelsHidden()
        }
        .accessibilityElement(children: .combine)
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}

/// A new rule, or one rule's words, before they are kept.
enum RuleSheet: Identifiable {
    case add
    case edit(LearnedRule)

    var id: String {
        switch self {
        case .add: return "add"
        case .edit(let rule): return rule.id
        }
    }
}

/// The sentence as it will be kept, shown before saving: the card is his own yes.
private struct RuleCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let sheet: RuleSheet
    @ObservedObject var store: RulesStore
    let dismiss: () -> Void
    @State private var text = ""
    @State private var saving = false
    @FocusState private var typing: Bool

    private var words: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            SheetTitle(lang.s(isAdd ? "learning.addTitle" : "learning.editTitle"))
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            SandyGroup(title: "", note: lang.s("learning.ruleNote")) {
                TextField(lang.s("learning.placeholder"), text: $text, axis: .vertical)
                    .lineLimit(2...5)
                    .focused($typing)
                    .sandyField()
            }
            SheetActions(title: lang.s("learning.save"), enabled: !words.isEmpty, busy: saving,
                          cancel: dismiss, run: save)
        }
        .onAppear {
            if case .edit(let rule) = sheet { text = rule.text }
            store.clearNotice()
            if isAdd { typing = true }
        }
    }

    private var isAdd: Bool {
        if case .add = sheet { return true }
        return false
    }

    private func save() {
        saving = true
        Task {
            let kept: Bool
            switch sheet {
            case .add: kept = await store.add(words, api: state.api)
            case .edit(let rule): kept = await store.edit(words, id: rule.id, api: state.api)
            }
            saving = false
            if kept {
                Haptics.play(.success)
                dismiss()
            }
        }
    }
}
