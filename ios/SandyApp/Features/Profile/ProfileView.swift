import SwiftUI

/// Profile (owner, 14 Dec), opened from his initial on Today: his name with his interests in a
/// line under it and a pencil to change them; then three groups, what she knows about him, what runs on its own,
/// and his devices, each row with its count read from the server now (a row with no cheap real
/// count shows none); then «الإعدادات» as one row (language, display, notifications,
/// permissions, weather, the account, help) and signing out.
struct ProfileView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var counts = ProfileCounts()
    @State private var showEdit = false
    @State private var asking: Ask?

    /// The name shown: the preferred one, else the name, else a warm default.
    private var displayName: String {
        let preferred = state.onboarding.preferredName.trimmingCharacters(in: .whitespaces)
        if !preferred.isEmpty { return preferred }
        let name = state.onboarding.name.trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? lang.s("profile.nameFallback") : name
    }

    var body: some View {
        // Its own stack: memory, the robot and the rest open pushed inside the profile sheet.
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                    QuietNote(state.onboarding.interests.isEmpty ? lang.s("profile.noInterests")
                              : state.onboarding.interests.joined(separator: lang.s("common.listSeparator")))
                    SandyGroup(title: lang.s("profile.group.knows")) {
                        row("brain", "tabs.memory", counts.facts) { LogView(kind: "fact") }
                        if state.showsPeople { row("person.2", "people.title", counts.people) { PeopleView() } }
                        if state.showsListen { row("ear", "listen.title", nil) { ListenView() } }
                        if state.showsRules {
                            row("text.badge.checkmark", "learning.rulesTitle", counts.rules) { RulesView() }
                        }
                        row("sparkles", "persona.title", nil) { PersonaView() }
                    }
                    if state.showsTasks || state.showsSkills || state.showsSuggestions || state.showsBrowser
                        || state.showsConnections {
                        SandyGroup(title: lang.s("profile.group.own")) {
                            if state.showsTasks {
                                row("checklist", "tasks.title", counts.tasks) { ScheduledTasksView() }
                            }
                            if state.showsSkills { row("book.pages", "skills.title", counts.skills) { SkillsView() } }
                            if state.showsSuggestions {
                                row("lightbulb", "learning.suggestionsTitle", counts.suggestions) { SuggestionsView() }
                            }
                            if state.showsBrowser { row("safari", "browser.title", counts.sites) { BrowserView() } }
                            if state.showsConnections {
                                row("link", "connections.title", counts.services) { ConnectionsView() }
                            }
                        }
                    }
                    SandyGroup(title: lang.s("profile.group.devices")) {
                        row("av.remote", "tabs.robot", nil, word: counts.robotWord(lang)) { RobotView() }
                        if state.showsIdle { row("face.smiling", "idle.title", nil) { IdleView() } }
                        row("house", "control.title", counts.devices) { ControlView() }
                    }
                    row("gearshape", "profile.settings", nil) { ProfileSettingsView() }
                    Button(lang.s("profile.signOut")) { asking = Ask(id: "signOut") }
                        .buttonStyle(.sandyLink)
                }
                .padding(Theme.Spacing.lg)
            }
            .background(SandyBackground())
            .navigationTitle(displayName)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button {
                        Haptics.play(.selection)
                        showEdit = true
                    } label: { Image(systemName: "pencil").cornerButton() }
                        .accessibilityLabel(lang.s("profile.edit"))
                }
            }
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
            .smallSheet(item: $asking) { ask, close in
                if ask.id == "unsent" {
                    ConfirmCard(title: lang.s("profile.signOutUnsent"), note: lang.s("profile.signOutUnsentNote"),
                                action: lang.s("profile.signOutAnyway"), dismiss: close) { state.signOut() }
                } else {
                    ConfirmCard(title: lang.s("profile.signOutAsk"), action: lang.s("profile.signOut"),
                                dismiss: close) {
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
        }
    }

    /// A row: its icon, its name, and its count (none when there is no real one).
    private func row<Destination: View>(_ icon: String, _ titleKey: String, _ count: String?, word: String? = nil,
                                        @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) {
            SandyRow(icon: icon, title: lang.s(titleKey), value: count ?? word)
                .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
    }
}

/// The profile's counts, each read from its own place on the server now; one that fails or
/// isn't on for this account stays nil and its row shows no number.
@MainActor
final class ProfileCounts: ObservableObject {
    @Published var facts: String?
    @Published var people: String?
    @Published var rules: String?
    @Published var tasks: String?
    @Published var skills: String?
    @Published var suggestions: String?
    @Published var sites: String?
    @Published var services: String?
    @Published var devices: String?
    @Published var robotOnline: Bool?

    /// The most memories one read brings: at that many the count says «200+», not a made-up total.
    static let factsLimit = 200

    static func text(_ n: Int?, limit: Int? = nil) -> String? {
        guard let n else { return nil }
        if let limit, n >= limit { return AppLocale.number(limit) + "+" }
        return AppLocale.number(n)
    }

    func robotWord(_ lang: LanguageManager) -> String? {
        robotOnline.map { lang.s($0 ? "robot.status.online" : "robot.status.offline") }
    }

    func load(api: APIClient, state: AppState) async {
        async let f = try? api.entries(kind: "fact", limit: Self.factsLimit)
        async let p = state.showsPeople ? try? api.people() : nil
        async let r = state.showsRules ? try? api.learnedRules() : nil
        async let t = state.showsTasks ? try? api.scheduledTasks() : nil
        async let k = state.showsSkills ? try? api.skills() : nil
        async let s = state.showsSuggestions ? try? api.suggestions() : nil
        async let b = state.showsBrowser ? try? api.browserSites() : nil
        async let c = state.showsConnections ? try? api.connections() : nil
        async let d = try? api.getDevices()
        async let n = try? api.getRobotLive()
        let (facts, people, rules, tasks, skills, suggestions, sites, services, devices, nodes)
            = await (f, p, r, t, k, s, b, c, d, n)
        self.facts = Self.text(facts?.count, limit: Self.factsLimit)
        self.people = Self.text(people?.people.count)
        self.rules = Self.text(rules?.rules.count)
        self.tasks = Self.text(tasks?.count)
        self.skills = Self.text(skills?.skills.count)
        self.suggestions = Self.text(suggestions?.suggestions.count)
        self.sites = Self.text(sites?.count)
        self.services = Self.text(services?.services.count)
        self.devices = Self.text(devices?.filter { !DevicesStore.isRobotPart($0) }.count)
        self.robotOnline = nodes?.isEmpty == false ? nodes?.contains { $0.online } : nil
    }
}

/// Everything about the app itself, one step in from the profile.
struct ProfileSettingsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var permissions = Permissions.shared
    @State private var showPaywall = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    link("person", "account.title") { AccountView() }
                    link("bell", "settings.notifications") { NotificationSettingsView() }
                    link("textformat.size", "profile.display") { DisplayPage() }
                    SandyRow(icon: "globe", title: lang.s("common.language")) { LanguageToggle().frame(width: 116) }
                    CurrencyRow()
                    link("cloud.sun", "weather.title") { WeatherView() }
                    link("chart.pie", "usage.title") { UsageView() }
                    Button { showPaywall = true } label: { SandyRow(icon: "star", title: lang.s("paywall.title")) }
                        .buttonStyle(.plain)
                }
                SandyGroup(title: lang.s("permissions.title")) {
                    permission("mic", "permissions.mic", off: permissions.micDenied)
                    permission("bell", "permissions.notifications", off: permissions.notificationsDenied)
                    PermissionCard(kind: .mic)
                    PermissionCard(kind: .notifications)
                }
                SandyGroup(title: lang.s("settings.sectionHelp")) {
                    link("text.bubble", "settings.support") { SupportView() }
                    web("lock", "settings.privacy", AppLinks.privacyPolicy)
                    web("doc.plaintext", "settings.terms", AppLinks.terms)
                    if state.showsDeveloper { link("hammer", "developer.title") { DeveloperView() } }
                }
                // Isolated, so «1.0 (1)» keeps its order inside the Arabic line.
                QuietNote(String(format: lang.s("settings.version"), "\u{2068}" + AppInfo.version + "\u{2069}"))
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("profile.settings"))
        .task { await permissions.refresh() }
        .sheet(isPresented: $showPaywall) {
            NavigationStack { PaywallView(subs: state.subscriptions) }
        }
    }

    private func link<Destination: View>(_ icon: String, _ titleKey: String,
                                         @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) { SandyRow(icon: icon, title: lang.s(titleKey)) }
            .buttonStyle(.plain)
    }

    private func web(_ icon: String, _ titleKey: String, _ page: URL) -> some View {
        Link(destination: page) {
            SandyRow(icon: icon, title: lang.s(titleKey)) {
                Image(systemName: "arrow.up.forward").symbol(Theme.Icon.sm).foregroundColor(Theme.Colors.quiet)
                    .accessibilityHidden(true)
            }
        }
        .buttonStyle(.plain)
    }

    private func permission(_ icon: String, _ titleKey: String, off: Bool) -> some View {
        SandyRow(icon: icon, title: lang.s(titleKey), value: lang.s(off ? "permissions.off" : "permissions.allowed"))
            .accessibilityElement(children: .combine)
    }
}
