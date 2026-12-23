import SwiftUI

/// Profile (owner, 14 Dec), opened from his initial on Today: his name with his interests in a
/// line under it and «عدّل»; then three groups, what she knows about him, what runs on its own,
/// and his devices, each row with its count read from the server now (a row with no cheap real
/// count shows none); then «الإعدادات» as one row (language, display, notifications,
/// permissions, weather, the account, help) and signing out.
struct ProfileView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var counts = ProfileCounts()
    @State private var showEdit = false
    @State private var asking: BubbleAsk?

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
                VStack(alignment: .leading, spacing: Theme.Spacing.section) {
                    header
                    group("profile.group.knows") {
                        row("brain", "tabs.memory", counts.facts) { LogView(kind: "fact") }
                        if state.showsPeople { row("person.2", "people.title", counts.people) { PeopleView() } }
                        if state.showsListen { row("ear", "listen.title", nil) { ListenView() } }
                        if state.showsRules {
                            row("text.badge.checkmark", "learning.rulesTitle", counts.rules) { RulesView() }
                        }
                        row("sparkles", "persona.title", nil) { PersonaView() }
                    }
                    if state.showsTasks || state.showsSkills || state.showsSuggestions || state.showsBrowser {
                        group("profile.group.own") {
                            if state.showsTasks {
                                row("checklist", "tasks.title", counts.tasks) { ScheduledTasksView() }
                            }
                            if state.showsSkills { row("book.pages", "skills.title", counts.skills) { SkillsView() } }
                            if state.showsSuggestions {
                                row("lightbulb", "learning.suggestionsTitle", counts.suggestions) { SuggestionsView() }
                            }
                            if state.showsBrowser { row("safari", "browser.title", counts.sites) { BrowserView() } }
                        }
                    }
                    group("profile.group.devices") {
                        row("av.remote", "tabs.robot", nil, word: counts.robotWord(lang)) { RobotView() }
                        if state.showsIdle { row("face.smiling", "idle.title", nil) { IdleView() } }
                        row("house", "control.title", counts.devices) { ControlView() }
                    }
                    VStack(spacing: 0) {
                        row("gearshape", "profile.settings", nil) { ProfileSettingsView() }
                    }
                    .groupCard()
                    signOutButton
                }
                .padding(Theme.Spacing.md)
                .padding(.bottom, Theme.Spacing.xl)
            }
            .background(SandyBackground())
            .navigationTitle(lang.s("profile.title"))
            .navigationBarTitleDisplayMode(.inline)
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
            .bubble(item: $asking) { ask, close in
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
                                asking = BubbleAsk(id: "unsent")
                            }
                        }
                    }
                }
            }
        }
    }

    /// His name big, his interests in his words under it, and «عدّل».
    private var header: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(displayName)
                .font(Theme.Typography.largeTitle)
                .foregroundColor(Theme.Colors.primaryText)
            HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
                Text(state.onboarding.interests.isEmpty ? lang.s("profile.noInterests")
                     : state.onboarding.interests.joined(separator: lang.s("common.listSeparator")))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(2)
                Spacer(minLength: 0)
                Button {
                    Haptics.play(.selection)
                    showEdit = true
                } label: {
                    Text(lang.s("profile.editShort"))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("profile.edit"))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, Theme.Spacing.sm)
    }

    private func group<Content: View>(_ titleKey: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(lang.s(titleKey))
                .scaledFont(13, weight: .semibold, design: .rounded)
                .foregroundColor(Theme.Colors.tertiaryText)
                .padding(.horizontal, Theme.Spacing.xs)
                .accessibilityAddTraits(.isHeader)
            VStack(spacing: 0) { content() }
                .groupCard()
        }
    }

    /// A row: its icon, its name, its count (none when there is no real one) and the way in.
    private func row<Destination: View>(_ icon: String, _ titleKey: String, _ count: String?, word: String? = nil,
                                        @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) {
            HStack(spacing: Theme.Spacing.md) {
                Image(systemName: icon)
                    .scaledFont(Theme.Icon.md, weight: .semibold)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                Text(lang.s(titleKey))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: Theme.Spacing.sm)
                if let value = count ?? word {
                    Text(value)
                        .font(Theme.Typography.subheadline.monospacedDigit())
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .contentTransition(.numericText())
                }
                Image(systemName: "chevron.forward")
                    .scaledFont(13, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .accessibilityHidden(true)
            }
            .frame(minHeight: 50)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
    }

    private var signOutButton: some View {
        Button { asking = BubbleAsk(id: "signOut") } label: {
            Text(lang.s("profile.signOut"))
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.danger)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(PressScale())
    }
}

private extension View {
    /// The one card level: rows on a flat card.
    func groupCard() -> some View {
        padding(.horizontal, Theme.Spacing.md)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Colors.card))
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
        async let d = try? api.getDevices()
        async let n = try? api.getRobotLive()
        let (facts, people, rules, tasks, skills, suggestions, sites, devices, nodes)
            = await (f, p, r, t, k, s, b, d, n)
        self.facts = Self.text(facts?.count, limit: Self.factsLimit)
        self.people = Self.text(people?.people.count)
        self.rules = Self.text(rules?.rules.count)
        self.tasks = Self.text(tasks?.count)
        self.skills = Self.text(skills?.skills.count)
        self.suggestions = Self.text(suggestions?.suggestions.count)
        self.sites = Self.text(sites?.count)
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
            VStack(alignment: .leading, spacing: Theme.Spacing.section) {
                section("common.language") { LanguageToggle().padding(.vertical, Theme.Spacing.md) }
                section("profile.display") { DisplayCard().padding(.vertical, Theme.Spacing.md) }
                section("settings.sectionApp") {
                    link("bell.badge", "settings.notifications") { NotificationSettingsView() }
                    divider
                    link("cloud.sun", "weather.title") { WeatherView() }
                    divider
                    Button { showPaywall = true } label: { rowLabel("crown", lang.s("paywall.title"),
                                                                    trailing: "chevron.forward") }
                        .buttonStyle(.plain)
                }
                section("permissions.title") {
                    permissionRow(icon: "mic", titleKey: "permissions.mic", off: permissions.micDenied)
                    divider
                    permissionRow(icon: "bell", titleKey: "permissions.notifications",
                                  off: permissions.notificationsDenied)
                    PermissionCard(kind: .mic)
                    PermissionCard(kind: .notifications)
                }
                section("settings.sectionAccount") {
                    link("person.crop.circle", "account.title") { AccountView() }
                    if state.showsDeveloper {
                        divider
                        link("hammer", "developer.title") { DeveloperView() }
                    }
                }
                section("settings.sectionHelp") {
                    link("bubble.left.and.text.bubble.right", "settings.support") { SupportView() }
                    divider
                    linkRow(icon: "hand.raised", titleKey: "settings.privacy", link: AppLinks.privacyPolicy)
                    divider
                    linkRow(icon: "doc.plaintext", titleKey: "settings.terms", link: AppLinks.terms)
                }
                // Isolated, so «1.0 (1)» keeps its order inside the Arabic line.
                Text(String(format: lang.s("settings.version"), "\u{2068}" + AppInfo.version + "\u{2069}"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .frame(maxWidth: .infinity)
            }
            .padding(Theme.Spacing.md)
            .padding(.bottom, Theme.Spacing.xl)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("profile.settings"))
        .task { await permissions.refresh() }
        .sheet(isPresented: $showPaywall) {
            NavigationStack { PaywallView(subs: state.subscriptions) }
        }
    }

    private var divider: some View {
        Rectangle().fill(Theme.Colors.hairline).frame(height: 1).padding(.leading, 44)
    }

    private func section<Content: View>(_ titleKey: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(lang.s(titleKey))
                .scaledFont(13, weight: .semibold, design: .rounded)
                .foregroundColor(Theme.Colors.tertiaryText)
                .padding(.horizontal, Theme.Spacing.xs)
                .accessibilityAddTraits(.isHeader)
            VStack(alignment: .leading, spacing: 0) { content() }
                .groupCard()
        }
    }

    private func rowLabel(_ icon: String, _ title: String, value: String = "",
                          valueColor: Color = Theme.Colors.tertiaryText,
                          trailing: String?) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(width: 28)
                .accessibilityHidden(true)
            Text(title)
                .font(Theme.Typography.body)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer(minLength: 0)
            if !value.isEmpty {
                Text(value)
                    .font(Theme.Typography.caption)
                    .foregroundColor(valueColor)
            }
            if let trailing {
                Image(systemName: trailing)
                    .scaledFont(13, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: 50)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func link<Destination: View>(_ icon: String, _ titleKey: String,
                                         @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) { rowLabel(icon, lang.s(titleKey), trailing: "chevron.forward") }
            .buttonStyle(.plain)
    }

    @ViewBuilder
    private func linkRow(icon: String, titleKey: String, link: String) -> some View {
        if let url = AppLinks.url(link) {
            Link(destination: url) { rowLabel(icon, lang.s(titleKey),
                                              trailing: "arrow.up.forward") }.buttonStyle(.plain)
        } else {
            rowLabel(icon, lang.s(titleKey), value: lang.s("settings.soon"), trailing: nil)
        }
    }

    private func permissionRow(icon: String, titleKey: String, off: Bool) -> some View {
        rowLabel(icon, lang.s(titleKey), value: lang.s(off ? "permissions.off" : "permissions.allowed"),
                 valueColor: off ? Theme.Colors.warn : Theme.Colors.success, trailing: nil)
    }
}

// MARK: - Editing the profile

/// His preferred name and his interests, in a Sandy sheet: the name big, the interests as chips
/// with a cross each and a field to add one. «احفظ» in the header saves; a failure says so.
private struct EditProfileSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    /// Takes (preferred name, interests) and throws on failure.
    let onSave: (String, [String]) async throws -> Void

    @State private var preferredName: String
    @State private var interests: [String]
    @State private var newInterest = ""
    @State private var saving = false
    @State private var errorMessage = ""
    @FocusState private var addFieldFocused: Bool

    init(preferredName: String, interests: [String],
         onSave: @escaping (String, [String]) async throws -> Void) {
        self.onSave = onSave
        _preferredName = State(initialValue: preferredName)
        _interests = State(initialValue: interests)
    }

    private var canAdd: Bool { !newInterest.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        SandySheet(title: lang.s("profile.edit"),
                   action: SheetAction(title: lang.s("common.save"), busy: saving, run: save)) {
            if !errorMessage.isEmpty {
                SandyNotice(errorMessage, kind: .gentleWarning)
                    .transition(.opacity.combined(with: .move(edge: .top)))
            }
            SheetSection(title: lang.s("profile.preferredNameEdit")) {
                TextField(lang.s("profile.namePlaceholder"), text: $preferredName)
                    .font(Theme.Typography.title)
                    .sheetField()
                    .disabled(saving)
            }
            SheetSection(title: lang.s("profile.interests"),
                         note: interests.isEmpty ? lang.s("profile.interestsHint") : nil) {
                if !interests.isEmpty {
                    ChipWrap(spacing: Theme.Spacing.sm) {
                        ForEach(interests, id: \.self) { item in
                            EditableChip(text: item) { remove(item) }
                                .transition(.scale.combined(with: .opacity))
                        }
                    }
                }
                HStack(spacing: Theme.Spacing.sm) {
                    TextField(lang.s("profile.addInterest"), text: $newInterest)
                        .focused($addFieldFocused)
                        .submitLabel(.done)
                        .onSubmit { addInterest() }
                        .disabled(saving)
                    Button { addInterest() } label: {
                        Image(systemName: "plus.circle.fill")
                            .scaledFont(Theme.Icon.lg)
                            .foregroundColor(canAdd ? Theme.Colors.accent : Theme.Colors.tertiaryText)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(.plain)
                    .disabled(!canAdd || saving)
                    .accessibilityLabel(lang.s("a11y.add"))
                }
                .sheetField()
            }
        }
    }

    private func addInterest() {
        let item = newInterest.trimmingCharacters(in: .whitespaces)
        guard !item.isEmpty, !interests.contains(item) else {
            newInterest = ""
            return
        }
        Haptics.play(.selection)
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.75).reduced) {
            interests.append(item)
        }
        newInterest = ""
        addFieldFocused = true
    }

    private func remove(_ item: String) {
        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced) {
            interests.removeAll { $0 == item }
        }
    }

    private func save() {
        // One typed and not added with the plus is his too.
        let typed = newInterest.trimmingCharacters(in: .whitespaces)
        if !typed.isEmpty, !interests.contains(typed) { interests.append(typed) }
        newInterest = ""
        saving = true
        withAnimation { errorMessage = "" }
        let name = preferredName.trimmingCharacters(in: .whitespaces)
        let cleaned = interests
        Task {
            do {
                try await onSave(name, cleaned)
                Haptics.play(.success)
                dismiss()
            } catch {
                withAnimation { errorMessage = lang.s("profile.saveFailed") }
            }
            saving = false
        }
    }
}

/// An interest with a small cross to take it out, in the edit sheet.
private struct EditableChip: View {
    @EnvironmentObject var lang: LanguageManager
    let text: String
    let onDelete: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Text(text)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.primaryText)
            Button(action: onDelete) {
                Image(systemName: "xmark")
                    .scaledFont(11, weight: .bold)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(width: 28, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(lang.s("a11y.removeInterest") + " " + text)
        }
        .padding(.leading, Theme.Spacing.md)
        .padding(.trailing, Theme.Spacing.xs)
        .background(Capsule().fill(Theme.Colors.surface))
    }
}

// MARK: - العرض

/// Text size and element size on top of the device's settings, and light / dark /
/// automatic. Every change is saved and applied at once; the preview shows it here.
private struct DisplayCard: View {
    @EnvironmentObject var lang: LanguageManager
    @Bindable private var display = DisplaySettings.shared

    private var textStep: Binding<Double> {
        Binding(get: { Double(display.textStep) }, set: { display.textStep = Int($0.rounded()) })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {

                Picker(lang.s("profile.display.appearance"), selection: $display.appearance) {
                    Text(lang.s("profile.display.system")).tag(DisplaySettings.Appearance.system)
                    Text(lang.s("profile.display.light")).tag(DisplaySettings.Appearance.light)
                    Text(lang.s("profile.display.dark")).tag(DisplaySettings.Appearance.dark)
                }
                .pickerStyle(.segmented)

                slider(("profile.display.text", "textformat.size"),
                       value: textStep,
                       range: Double(DisplaySettings.textSteps.lowerBound)
                           ... Double(DisplaySettings.textSteps.upperBound),
                       step: 1, valueText: stepText)
                slider(("profile.display.elements", "square.resize"),
                       value: $display.elementScale, range: DisplaySettings.elementRange, step: 0.05,
                       valueText: display.elementScale.formatted(.percent.precision(.fractionLength(0))
                           .locale(AppLocale.current)))

                preview

                if display.textStep != 0 || display.elementScale != 1 {
                    Button(lang.s("profile.display.reset")) {
                        withAnimation {
                            display.textStep = 0
                            display.elementScale = 1
                        }
                    }
                    .font(Theme.Typography.callout)
                    .foregroundColor(Theme.Colors.accent)
                }
            }
        }
    }

    private var stepText: String {
        display.textStep == 0 ? lang.s("profile.display.deviceSize")
            : (display.textStep > 0 ? "+" : "−") + AppLocale.number(abs(display.textStep))
    }

    private func slider(_ title: (key: String, icon: String), value: Binding<Double>,
                        range: ClosedRange<Double>, step: Double, valueText: String) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            HStack {
                Label(lang.s(title.key), systemImage: title.icon)
                    .font(Theme.Typography.callout)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer()
                Text(valueText)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            Slider(value: value, in: range, step: step)
                .tint(Theme.Colors.accent)
                .accessibilityLabel(lang.s(title.key))
                .accessibilityValue(valueText)
        }
    }

    /// What a row of the app looks like with these settings.
    private var preview: some View {
        HStack(spacing: Theme.Spacing.md) {
            SandyAvatar(size: 34 * display.elementScale, mood: .happy)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(lang.s("profile.display.previewTitle"))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                Text(lang.s("profile.display.previewBody"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            Image(systemName: "checkmark.circle.fill")
                .scaledFont(Theme.Icon.lg)
                .foregroundColor(Theme.Colors.success)
                .accessibilityHidden(true)
        }
        .padding(Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous).fill(Theme.Colors.surface))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("profile.display.preview"))
    }
}
