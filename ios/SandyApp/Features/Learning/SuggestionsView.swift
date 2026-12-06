import SwiftUI

/// What Sandy noticed he does again and again, and offers to do on her own: a card for each
/// with her question and three answers («اعمليها», «لأ», «ولا مرة»); below, what was set up
/// and what he did not want, to read only. Opened from Profile or `sandy://suggestions`.
struct SuggestionsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = SuggestionsStore()
    @State private var answering: String?

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if !store.done.isEmpty {
                SandyNotice(store.done, kind: .info).listRowBackground(Color.clear)
            }
            Section {
                if store.open.isEmpty && !store.loading {
                    Text(lang.s("learning.suggestionsEmpty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.open) { card($0) }
            } footer: {
                Text(String(format: lang.s("learning.today"), number(store.today.offered),
                            number(store.today.max)))
            }
            if !store.accepted.isEmpty {
                Section(lang.s("learning.accepted")) {
                    ForEach(store.accepted) { quiet($0) }
                }
            }
            if !store.unwanted.isEmpty {
                Section(lang.s("learning.unwanted")) {
                    ForEach(store.unwanted) { quiet($0) }
                }
            }
        }
        .overlay { if store.loading && store.suggestions.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("learning.suggestionsTitle"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await store.load(api: state.api) }
        .refreshable { await store.load(api: state.api) }
    }

    private func card(_ s: Suggestion) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(s.text).font(Theme.Typography.body)
            HStack(spacing: Theme.Spacing.sm) {
                Button(lang.s("learning.doIt")) { answer(s.id) { await store.accept(id: s.id, api: state.api) } }
                    .buttonStyle(.borderedProminent)
                Button(lang.s("learning.no")) {
                    answer(s.id) { await store.refuse(id: s.id, never: false, api: state.api) }
                }
                .buttonStyle(.bordered)
                Button(lang.s("learning.never"), role: .destructive) {
                    answer(s.id) { await store.refuse(id: s.id, never: true, api: state.api) }
                }
                .buttonStyle(.bordered)
            }
            .disabled(answering == s.id)
        }
        .padding(.vertical, 4)
    }

    private func quiet(_ s: Suggestion) -> some View {
        Text(s.text)
            .font(Theme.Typography.caption)
            .foregroundColor(Theme.Colors.secondaryText)
    }

    private func answer(_ id: String, _ work: @escaping () async -> Void) {
        answering = id
        Task {
            await work()
            answering = nil
        }
    }

    private func number(_ n: Int) -> String { n.formatted(.number.locale(AppLocale.current)) }
}
