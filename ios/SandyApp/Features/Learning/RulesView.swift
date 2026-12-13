import SwiftUI

/// His rules: the words Sandy goes by in every reply. Kept by talk on his yes («قصّري», «no
/// emojis»); here each is read, paused or brought back, its words changed, added with «+», or
/// removed with a swipe (asked first).
struct RulesView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = RulesStore()
    @State private var editing: RuleSheet?
    @State private var removing: LearnedRule?

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            Section {
                if store.rules.isEmpty && !store.loading {
                    Text(lang.s("learning.rulesEmpty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.rules) { rule in
                    row(rule)
                        .contentShape(Rectangle())
                        .onTapGesture { editing = .edit(rule) }
                        .swipeActions(edge: .trailing) {
                            Button(lang.s("learning.remove"), role: .destructive) { removing = rule }
                        }
                }
            } footer: {
                if !store.rules.isEmpty {
                    Text(String(format: lang.s("learning.rulesCount"), number(store.rules.count),
                                number(store.max)))
                }
            }
        }
        .overlay { if store.loading && store.rules.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("learning.rulesTitle"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { editing = .add } label: { Image(systemName: "plus") }
                    .accessibilityLabel(lang.s("learning.add"))
            }
        }
        .confirmationDialog(lang.s("learning.removeAsk"), isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible,
            presenting: removing) { rule in
            Button(lang.s("learning.remove"), role: .destructive) {
                Task { await store.remove(id: rule.id, api: state.api) }
            }
        } message: { rule in
            Text(rule.text)
        }
        .sheet(item: $editing) { sheet in
            RuleEditSheet(sheet: sheet, store: store)
                .environmentObject(state)
                .environmentObject(lang)
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    private func row(_ rule: LearnedRule) -> some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 4) {
                Text(rule.text)
                    .font(Theme.Typography.body)
                    .foregroundColor(rule.paused ? Theme.Colors.tertiaryText : Theme.Colors.primaryText)
                if let date = rule.date {
                    Text(date.formatted(.dateTime.day().month().year().locale(AppLocale.current)))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            }
            Spacer(minLength: 8)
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

/// The sentence as it will be kept, shown before saving: the screen is his own yes.
private struct RuleEditSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let sheet: RuleSheet
    @ObservedObject var store: RulesStore
    @State private var text = ""
    @State private var saving = false

    private var words: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Form {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
                }
                Section {
                    TextField(lang.s("learning.placeholder"), text: $text, axis: .vertical)
                        .lineLimit(2...5)
                } footer: {
                    Text(lang.s("learning.ruleNote"))
                }
            }
            .navigationTitle(lang.s(isAdd ? "learning.addTitle" : "learning.editTitle"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("learning.cancel")) { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("learning.save")) { save() }
                        .disabled(saving || words.isEmpty)
                }
            }
        }
        .onAppear {
            if case .edit(let rule) = sheet { text = rule.text }
            store.clearNotice()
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
            if kept { dismiss() }
        }
    }
}
