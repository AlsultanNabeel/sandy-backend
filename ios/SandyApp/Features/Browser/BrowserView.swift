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
    var focus: String? = nil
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
                Button { adding = "" } label: { Label(lang.s("browser.addSite"), systemImage: "plus") }
            }
        }
        .sheet(item: Binding(get: { adding.map(AddingSite.init) }, set: { adding = $0?.id })) { item in
            AddSiteSheet(typed: item.id, store: store)
                .environmentObject(state)
                .environmentObject(lang)
        }
    }

    private var list: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            Section {
                StopAllButton(stopped: store.stopped) { value in
                    Task { await store.setStopped(value, api: state.api) }
                }
            } footer: {
                Text(lang.s("browser.stopFooter"))
            }
            if !store.jobs.isEmpty {
                Section(lang.s("browser.live")) {
                    ForEach(store.jobs) { job in
                        NavigationLink {
                            LiveBrowserView(jobId: job.id)
                        } label: {
                            LabeledContent(job.site, value: lang.s("browser.status." + job.status))
                        }
                    }
                }
            }
            Section {
                if store.sites.isEmpty && !store.loading {
                    Text(lang.s("browser.empty"))
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(store.sites) { site in
                    SiteRow(site: site, store: store)
                        .id(site.site)
                        .listRowBackground(site.site == focus ? Theme.Colors.accent.opacity(0.12) : nil)
                }
            } header: {
                Text(lang.s("browser.sites"))
            } footer: {
                Text(lang.s("browser.levelsFooter"))
            }
        }
        .overlay { if store.loading && store.sites.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("browser.title"))
        .navigationBarTitleDisplayMode(.inline)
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
                    .sheetField()
                    .environment(\.layoutDirection, .leftToRight)
                if !problem.isEmpty {
                    SandyNotice(problem, kind: .gentleWarning)
                }
                SheetSection(title: lang.s("browser.level"), note: lang.s("browser.levelsFooter")) {
                    Picker(lang.s("browser.level"), selection: $level) {
                        ForEach(BrowserSite.levels, id: \.self) { level in
                            Text(lang.s("browser.level." + level)).tag(level)
                        }
                    }
                    .pickerStyle(.segmented)
                }
                Text(lang.s("browser.addFooter"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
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
        Button(role: stopped ? nil : .destructive) {
            change(!stopped)
        } label: {
            Label(lang.s(stopped ? "browser.resume" : "browser.stop"),
                  systemImage: stopped ? "play.circle.fill" : "stop.circle.fill")
                .font(Theme.Typography.headline)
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
            HStack {
                Text(site.site).font(Theme.Typography.headline).lineLimit(1)
                Spacer(minLength: 0)
                if site.signedIn {
                    Text(lang.s("browser.signedIn"))
                        .font(Theme.Typography.caption.weight(.semibold))
                        .foregroundColor(Theme.Colors.accent)
                }
            }
            Picker(lang.s("browser.level"), selection: Binding(
                get: { site.level },
                set: { new in Task { await store.setLevel(new, site: site.site, api: state.api) } })) {
                ForEach(BrowserSite.levels, id: \.self) { level in
                    Text(lang.s("browser.level." + level)).tag(level)
                }
            }
            .pickerStyle(.segmented)
            if site.signedIn {
                Button(lang.s("browser.signOut"), role: .destructive) {
                    Task { await store.signOut(site: site.site, api: state.api) }
                }
                .font(Theme.Typography.caption)
            }
            hosts(site.trusted, title: "browser.trusted", site: site.site)
            hosts(site.refused, title: "browser.refused", site: site.site)
        }
        .padding(.vertical, Theme.Spacing.xs)
    }

    /// His answers about the other addresses the site talks to (allowed, or told no), each forgotten here.
    @ViewBuilder
    private func hosts(_ list: [String], title: String, site: String) -> some View {
        if !list.isEmpty {
            Text(lang.s(title))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
            ForEach(list, id: \.self) { host in
                HStack {
                    Text(verbatim: host).font(Theme.Typography.caption).lineLimit(1)
                        .environment(\.layoutDirection, .leftToRight)
                    Spacer(minLength: 0)
                    Button(role: .destructive) {
                        Task { await store.forget(host: host, site: site, api: state.api) }
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel(String(format: lang.s("browser.forgetHost"), host))
                }
            }
        }
    }
}
