import SwiftUI

/// The browser, from Profile: the emergency stop, «Sandy's browser» for each open fill, and
/// the sites she may open, each with what she may do there, «طلّعها» for his sign-in and the
/// other addresses he let it talk to, each taken back with a tap;
/// «أضف موقع» adds one by its name. Opened from a refusal in Sandy's reply
/// (`sandy://browser/site?site=`) on that site: shown marked, or offered to add when not listed.
/// What she may do is his alone to change, here.
struct BrowserView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = BrowserStore()
    var focus: String?
    @State private var adding: String?

    var body: some View {
        ScrollViewReader { proxy in
            list
                .task {
                    await store.load(api: state.api)
                    guard let focus else { return }
                    if store.sites.contains(where: { $0.site == focus }) {
                        withAnimation { proxy.scrollTo(focus, anchor: .center) }
                    } else {
                        adding = focus
                    }
                }
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { adding = "" } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("browser.addSite"))
            }
        }
        .sheet(item: Binding(get: { adding.map(AddingSite.init) }, set: { adding = $0?.id })) { item in
            AddSiteSheet(typed: item.id, store: store)
                .environmentObject(state)
                .environmentObject(lang)
        }
    }

    private var list: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            StopAllButton(stopped: store.stopped) { value in
                Task { await store.setStopped(value, api: state.api) }
            }
            QuietNote(lang.s("browser.stopFooter"))
            if !store.jobs.isEmpty {
                SandySection(lang.s("browser.live")) {
                    CardRows(store.jobs) { job in
                        SandyListLink {
                            LiveBrowserView(jobId: job.id)
                        } label: {
                            SandyRow(icon: "eye", title: job.site, value: lang.s("browser.status." + job.status))
                        }
                    }
                }
            }
            SandySection(lang.s("browser.sites")) {
                if store.sites.isEmpty && !store.loading {
                    EmptyStage(line: lang.s("browser.empty"))
                }
                ForEach(store.sites) { site in
                    SiteRow(site: site, store: store)
                        .padding(.horizontal, Theme.Spacing.md)
                        .padding(.vertical, Theme.Spacing.sm)
                        .cardSurface(fill: site.site == focus ? Theme.Colors.surface2 : Theme.Colors.surface1)
                        .id(site.site)
                }
                QuietNote(lang.s("browser.levelsFooter"))
            }
        }
        .overlay { if store.loading && store.sites.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("browser.title"))
        .pullToRefresh { await store.load(api: state.api) }
    }
}

private struct AddingSite: Identifiable { let id: String }

/// «أضف موقع»: the domain and what she may do there, read only unless he picks another.
struct AddSiteSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @State var typed: String
    @ObservedObject var store: BrowserStore
    @State private var level = BrowserSite.read
    @State private var problem = ""
    @State private var saving = false

    var body: some View {
        SandySheet(title: lang.s("browser.addSite"),
                   action: SheetAction(title: lang.s("browser.add"),
                                       enabled: !BrowserSite.name(of: typed).isEmpty,
                                       busy: saving, run: add)) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                TextField(lang.s("browser.siteName"), text: $typed, prompt: Text(verbatim: "example.com"))
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .onSubmit(add)
                    .sandyField()
                    .environment(\.layoutDirection, .leftToRight)
                if !problem.isEmpty {
                    SandyNotice(problem, kind: .gentleWarning)
                }
                SandyGroup(title: lang.s("browser.level"), note: lang.s("browser.levelsFooter")) {
                    SandySegments(options: BrowserSite.levels.map { ($0, lang.s("browser.level." + $0)) },
                                  picked: $level)
                }
                QuietNote(lang.s("browser.addFooter"))
            }
        }
    }

    private func add() {
        guard !saving, !BrowserSite.name(of: typed).isEmpty else { return }
        saving = true
        problem = ""
        Task {
            let said = await store.addSite(typed, level: level, api: state.api)
            saving = false
            if let said { problem = said } else { Haptics.play(.success); dismiss() }
        }
    }
}

/// «وقّفي كل شي», or «رجّعي كل شي» once stopped: one tap either way.
struct StopAllButton: View {
    @EnvironmentObject var lang: LanguageManager
    let stopped: Bool
    let change: (Bool) -> Void

    var body: some View {
        SandyButton(title: lang.s(stopped ? "browser.resume" : "browser.stop"), weight: stopped ? .main : .second) {
            change(!stopped)
        }
        .accessibilityHint(lang.s(stopped ? "browser.resumeHint" : "browser.stopHint"))
    }
}

private struct SiteRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let site: BrowserSite
    @ObservedObject var store: BrowserStore

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            SandyRow(icon: "globe", title: site.site, value: site.signedIn ? lang.s("browser.signedIn") : nil)
            SandySegments(options: BrowserSite.levels.map { ($0, lang.s("browser.level." + $0)) }, picked: Binding(
                get: { site.level }, set: { setLevel($0) }))
                .accessibilityElement(children: .contain)
                .accessibilityLabel(lang.s("browser.level"))
            if site.signedIn {
                Button(lang.s("browser.signOut")) { Task { await store.signOut(site: site.site, api: state.api) } }
                    .buttonStyle(.sandyLink)
            }
            hosts(site.trusted, title: "browser.trusted", site: site.site)
            hosts(site.refused, title: "browser.refused", site: site.site)
        }
    }

    private func setLevel(_ new: String) {
        Task { await store.setLevel(new, site: site.site, api: state.api) }
    }

    /// His answers about the other addresses the site talks to (allowed, or told no), each forgotten here.
    @ViewBuilder
    private func hosts(_ list: [String], title: String, site: String) -> some View {
        if !list.isEmpty {
            QuietNote(lang.s(title))
            ForEach(list, id: \.self) { host in
                HStack {
                    Text(verbatim: host).font(Theme.Typography.quiet).lineLimit(1)
                        .environment(\.layoutDirection, .leftToRight)
                    Spacer(minLength: 0)
                    Button {
                        Task { await store.forget(host: host, site: site, api: state.api) }
                    } label: {
                        Image(systemName: "xmark").bareButton()
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel(String(format: lang.s("browser.forgetHost"), host))
                }
            }
        }
    }
}
