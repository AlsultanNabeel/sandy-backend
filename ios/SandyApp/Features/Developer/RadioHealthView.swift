import SwiftUI

/// The owner's radio page: each curated station and its backup, whether the last check heard it,
/// benched after two failures in a row, and how often it died on a phone; and a check now.
struct RadioHealthView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var rows: [RadioHealthRow] = []
    @State private var notice = ""
    @State private var loading = false

    var body: some View {
        List {
            if !notice.isEmpty {
                SandyNotice(notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            Section {
                Button(lang.s("radio.check")) { checkNow() }
            }
            ForEach(Self.moods(rows), id: \.self) { mood in
                Section(mood) {
                    ForEach(rows.filter { $0.mood == mood }) { row in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.name).font(Theme.Typography.headline).lineLimit(1)
                            Text(Self.line(row.link))
                                .font(Theme.Typography.caption)
                                .foregroundColor(row.link.benched ? Theme.Colors.danger : Theme.Colors.secondaryText)
                            Text(lang.s("radio.backup") + ": " + Self.line(row.backup))
                                .font(Theme.Typography.caption)
                                .foregroundColor(row.backup.benched ? Theme.Colors.danger : Theme.Colors.secondaryText)
                        }
                    }
                }
            }
        }
        .overlay { if loading && rows.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("radio.health"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .pullToRefresh { await load() }
    }

    /// The moods in the order the curated file gives them.
    static func moods(_ rows: [RadioHealthRow]) -> [String] {
        var seen: [String] = []
        for row in rows where !seen.contains(row.mood) { seen.append(row.mood) }
        return seen
    }

    /// «Benched · 3 in a row · mp3», «Playing», «Not checked».
    static func line(_ link: RadioHealthRow.Link) -> String {
        var parts = [L10nRadio.s(link.benched ? "benched"
                                 : link.ok == true ? "ok" : link.ok == false ? "dead" : "unchecked")]
        if link.failsInRow > 0 {
            parts.append(LanguageManager.shared.n("radio.fails", link.failsInRow))
        }
        if link.phoneDead > 0 {
            parts.append(String(format: L10nRadio.s("phoneDead"),
                                link.phoneDead.formatted(.number.locale(AppLocale.current))))
        }
        if !link.codec.isEmpty { parts.append(link.codec) }
        return parts.joined(separator: " · ")
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            rows = try await state.api.ownerRadioHealth()
            notice = ""
        } catch {
            notice = L10nRadio.s("loadFailed")
        }
    }

    private func checkNow() {
        Task {
            do {
                try await state.api.ownerRadioCheck()
                notice = L10nRadio.s("checking")
            } catch {
                notice = L10nRadio.s("loadFailed")
            }
        }
    }
}
