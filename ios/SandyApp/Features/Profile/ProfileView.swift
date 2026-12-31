import SwiftUI

/// حسابي, from the corner of the four tabs: who he is, how she is with him and what she knows, what
/// she does on its own, and the way to the settings. A row says how many are behind it, read from
/// the server now; one with no real count shows none.
struct ProfileView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var counts = ProfileCounts()
    @State private var showEdit = false

    /// The name shown: the preferred one, else the name, else a warm default.
    private var displayName: String {
        let preferred = state.onboarding.preferredName.trimmingCharacters(in: .whitespaces)
        if !preferred.isEmpty { return preferred }
        let name = state.onboarding.name.trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? lang.s("profile.nameFallback") : name
    }

    private var worksAlone: Bool {
        state.showsTasks || state.showsBrowser || state.showsConnections || state.showsSuggestions
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                SandyCard {
                    Button { showEdit = true } label: {
                        SandyRow(icon: "person", title: displayName,
                                 detail: state.onboarding.interests.isEmpty ? lang.s("profile.noInterests")
                                     : state.onboarding.interests.joined(separator: lang.s("common.listSeparator")))
                    }
                    .accessibilityHint(lang.s("profile.edit"))
                }
                CardGroup(title: lang.s("tabs.sandy")) {
                    row("theatermasks", "persona.title") { PersonaView() }
                    row("brain", "everything.facts", counts.facts) { LogView(kind: "fact") }
                    if state.showsRules {
                        row("text.badge.checkmark", "learning.rulesTitle", counts.rules) { RulesView() }
                    }
                    if state.showsSkills { row("book.pages", "skills.title", counts.skills) { SkillsView() } }
                    if state.showsIdle { row("sparkles", "idle.title") { IdleView() } }
                }
                if worksAlone {
                    CardGroup(title: lang.s("profile.group.own")) {
                        if state.showsTasks { row("checklist", "tasks.title", counts.tasks) { ScheduledTasksView() } }
                        if state.showsBrowser { row("safari", "browser.title", counts.sites) { BrowserView() } }
                        if state.showsConnections {
                            row("link", "connections.title", counts.services) { ConnectionsView() }
                        }
                        if state.showsSuggestions {
                            row("lightbulb", "learning.suggestionsTitle", counts.suggestions) { SuggestionsView() }
                        }
                    }
                }
                SandyCard { row("gearshape", "profile.settings") { ProfileSettingsView() } }
            }
            .buttonStyle(.row)
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("today.profile"))
        .task {
            await state.refreshOnboarding()
            await counts.load(api: state.api, state: state)
        }
        .pullToRefresh { await counts.load(api: state.api, state: state) }
        .sheet(isPresented: $showEdit) {
            EditProfileSheet(
                preferredName: state.onboarding.preferredName,
                interests: state.onboarding.interests
            ) { name, items in
                try await state.saveProfile(preferredName: name, interests: items)
            }
        }
    }

    /// A row: its icon, its name, and its count (none when there is no real one).
    private func row<Destination: View>(_ icon: String, _ titleKey: String, _ count: String? = nil,
                                        @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) {
            SandyRow(icon: icon, title: lang.s(titleKey), value: count).accessibilityElement(children: .combine)
        }
    }
}

/// The page's counts, each read from its own place on the server now; one that fails or isn't on
/// for this account stays nil and its row shows no number.
@MainActor
final class ProfileCounts: ObservableObject {
    @Published var facts: String?
    @Published var rules: String?
    @Published var tasks: String?
    @Published var skills: String?
    @Published var suggestions: String?
    @Published var sites: String?
    @Published var services: String?

    /// The most memories one read brings: at that many the count says «200+», not a made-up total.
    static let factsLimit = 200

    static func text(_ n: Int?, limit: Int? = nil) -> String? {
        guard let n else { return nil }
        if let limit, n >= limit { return AppLocale.number(limit) + "+" }
        return AppLocale.number(n)
    }

    func load(api: APIClient, state: AppState) async {
        async let f = try? api.entries(kind: "fact", limit: Self.factsLimit)
        async let r = state.showsRules ? try? api.learnedRules() : nil
        async let t = state.showsTasks ? try? api.scheduledTasks() : nil
        async let k = state.showsSkills ? try? api.skills() : nil
        async let s = state.showsSuggestions ? try? api.suggestions() : nil
        async let b = state.showsBrowser ? try? api.browserSites() : nil
        async let c = state.showsConnections ? try? api.connections() : nil
        let (facts, rules, tasks, skills, suggestions, sites, services) = await (f, r, t, k, s, b, c)
        self.facts = Self.text(facts?.count, limit: Self.factsLimit)
        self.rules = Self.text(rules?.rules.count)
        self.tasks = Self.text(tasks?.count)
        self.skills = Self.text(skills?.skills.count)
        self.suggestions = Self.text(suggestions?.suggestions.count)
        self.sites = Self.text(sites?.count)
        self.services = Self.text(services?.services.count)
    }
}

/// Everything about the app itself, one step in from his account, and signing out at its end.
struct ProfileSettingsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var permissions = Permissions.shared
    @State private var showPaywall = false
    @State private var asking: Ask?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                SandyCard {
                    link("bell", "settings.notifications") { NotificationSettingsView() }
                    link("textformat.size", "profile.display") { DisplayPage() }
                    SandyRow(icon: "globe", title: lang.s("common.language")) { LanguageToggle().frame(width: 116) }
                    CurrencyRow()
                }
                SandyCard {
                    link("person", "account.title") { AccountView() }
                    link("chart.pie", "usage.title") { UsageView() }
                    Button { showPaywall = true } label: { SandyRow(icon: "star", title: lang.s("paywall.title")) }
                }
                permissionGroup
                CardGroup(title: lang.s("settings.sectionHelp")) {
                    link("text.bubble", "settings.support") { SupportView() }
                    web("lock", "settings.privacy", AppLinks.privacyPolicy)
                    web("doc.plaintext", "settings.terms", AppLinks.terms)
                    if state.showsDeveloper { link("hammer", "developer.title") { DeveloperView() } }
                }
                VStack(spacing: Theme.Spacing.md) {
                    SandyButton(title: lang.s("profile.signOut"), weight: .second) { asking = Ask(id: "signOut") }
                    // Isolated, so «1.0 (1)» keeps its order inside the Arabic line.
                    QuietNote(String(format: lang.s("settings.version"), "\u{2068}" + AppInfo.version + "\u{2069}"))
                }
            }
            .buttonStyle(.row)
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("profile.settings"))
        .task { await permissions.refresh() }
        .sheet(isPresented: $showPaywall) {
            NavigationStack { PaywallView(subs: state.subscriptions) }
        }
        .smallSheet(item: $asking) { ask, close in signOutCard(ask, close) }
    }

    private var permissionGroup: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
            CardGroup(title: lang.s("permissions.title")) {
                permission("mic", "permissions.mic", off: permissions.micDenied)
                permission("bell", "permissions.notifications", off: permissions.notificationsDenied)
            }
            PermissionCard(kind: .mic)
            PermissionCard(kind: .notifications)
        }
    }

    @ViewBuilder private func signOutCard(_ ask: Ask, _ close: @escaping () -> Void) -> some View {
        if ask.id == "unsent" {
            ConfirmCard(title: lang.s("profile.signOutUnsent"), note: lang.s("profile.signOutUnsentNote"),
                        action: lang.s("profile.signOutAnyway"), dismiss: close) { state.signOut() }
        } else {
            ConfirmCard(title: lang.s("profile.signOutAsk"), action: lang.s("profile.signOut"), dismiss: close) {
                // Unsent changes go first; whatever is still waiting is warned about.
                Task {
                    if await state.sendUnsent() { state.signOut() } else {
                        try? await Task.sleep(for: .milliseconds(400))
                        asking = Ask(id: "unsent")
                    }
                }
            }
        }
    }

    private func link<Destination: View>(_ icon: String, _ titleKey: String,
                                         @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) { SandyRow(icon: icon, title: lang.s(titleKey)) }
    }

    private func web(_ icon: String, _ titleKey: String, _ page: URL) -> some View {
        Link(destination: page) {
            SandyRow(icon: icon, title: lang.s(titleKey)) {
                Image(systemName: "arrow.up.forward").symbol(13, weight: .semibold)
                    .foregroundColor(Theme.Colors.quiet)
                    .accessibilityHidden(true)
            }
        }
        .buttonStyle(.rowAction)
    }

    private func permission(_ icon: String, _ titleKey: String, off: Bool) -> some View {
        SandyRow(icon: icon, title: lang.s(titleKey), value: lang.s(off ? "permissions.off" : "permissions.allowed"))
            .accessibilityElement(children: .combine)
    }
}
