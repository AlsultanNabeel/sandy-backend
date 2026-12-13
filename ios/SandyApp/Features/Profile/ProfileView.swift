import SwiftUI

/// تبويب حسابي — هوية دافئة: أفاتار ساندي + الاسم المفضّل + الاهتمامات (شارات)
/// + تعديل الملف بشيت أنيق + تسجيل خروج. كله بنظام تصميم ساندي (Theme/Components).
struct ProfileView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var showEdit = false
    @State private var confirmSignOut = false
    @State private var warnUnsent = false
    @ObservedObject private var permissions = Permissions.shared
    /// يفتح شاشة الاشتراك (ساندي بريميوم) كورقة.
    @State private var showPaywall = false
    /// لإظهار الشارات بحركة لطيفة عند الدخول.
    @State private var appeared = false

    /// الاسم المعروض: المفضّل ← الاسم ← افتراضي ودّي.
    private var displayName: String {
        let preferred = state.onboarding.preferredName.trimmingCharacters(in: .whitespaces)
        if !preferred.isEmpty { return preferred }
        let name = state.onboarding.name.trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? lang.s("profile.nameFallback") : name
    }

    private var interests: [String] { state.onboarding.interests }

    var body: some View {
        // NavigationStack حتى صفحات الأرشيف (الذاكرة/الخط الزمني/الروبوت) تنفتح
        // كدفعات داخل شيت الحساب — هاي مش تبويبات بعد الآن.
        NavigationStack {
            ZStack {
                SandyBackground()

                ScrollView {
                    VStack(spacing: Theme.Spacing.lg) {
                        header

                        sectionTitle("settings.sectionAccount")
                        premiumCard
                        preferredNameCard
                        interestsCard
                        editButton

                        sectionTitle("profile.forYou")
                        forYouCard
                        sectionTitle("settings.sectionSandy")
                        sandyCard
                        sectionTitle("profile.advanced")
                        advancedCard

                        sectionTitle("settings.sectionApp")
                        languageCard
                        DisplayCard()
                        notificationsCard
                        permissionsCard

                        sectionTitle("settings.sectionHelp")
                        helpCard

                        signOutButton
                        // Isolated, so «1.0 (1)» keeps its order inside the Arabic line.
                        Text(String(format: lang.s("settings.version"), "\u{2068}" + AppInfo.version + "\u{2069}"))
                            .font(Theme.Typography.caption)
                            .foregroundColor(Theme.Colors.tertiaryText)
                            .padding(.top, Theme.Spacing.xs)
                    }
                    .padding(Theme.Spacing.md)
                }
            }
            .navigationTitle(lang.s("profile.title"))
            .navigationBarTitleDisplayMode(.inline)
            .task { await state.refreshOnboarding() }
            .onAppear {
                withAnimation(Animation.spring(response: 0.55, dampingFraction: 0.8).reduced) { appeared = true }
            }
            .sheet(isPresented: $showEdit) {
                EditProfileSheet(
                    preferredName: state.onboarding.preferredName,
                    interests: state.onboarding.interests
                ) { name, items in
                    try await state.saveProfile(preferredName: name, interests: items)
                }
            }
            .sheet(isPresented: $showPaywall) {
                NavigationStack { PaywallView(subs: state.subscriptions) }
            }
        }
    }

    // MARK: - بطاقة الاشتراك (ساندي بريميوم)

    /// مدخل الاشتراك — يفتح شاشة الدفع. صف واحد بارز فوق الأرشيف.
    private var premiumCard: some View {
        Button { showPaywall = true } label: {
            HStack(spacing: Theme.Spacing.md) {
                Image(systemName: "crown.fill")
                    .scaledFont(Theme.Icon.md, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                    .frame(width: 28)
                Text(lang.s("paywall.title"))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                Image(systemName: "chevron.forward")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            .padding(Theme.Spacing.md)
            .frame(maxWidth: .infinity)
            .liquidGlass(cornerRadius: Theme.Radius.card)
        }
        .buttonStyle(.plain)
    }

    // MARK: - Tools, split by who they are for

    /// What he uses himself: Sandy's tasks, his people, his album, the weather.
    private var forYouCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                if state.showsTasks {
                    archiveRow(icon: "checklist", titleKey: "tasks.title") { ScheduledTasksView() }
                }
                if state.showsPeople {
                    archiveRow(icon: "person.2", titleKey: "people.title") { PeopleView() }
                }
                archiveRow(icon: "photo.stack.fill", titleKey: "sandy.photos") { PhotosView() }
                archiveRow(icon: "cloud.sun.fill", titleKey: "weather.title") { WeatherView() }
            }
        }
    }

    /// Sandy herself: what she knows (the log's `fact` kind), who she is, her skills and
    /// rules, and the robot.
    private var sandyCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                archiveRow(icon: "brain", titleKey: "tabs.memory") { LogView(kind: "fact") }
                archiveRow(icon: "sparkles", titleKey: "persona.title") { PersonaView() }
                if state.showsSkills {
                    archiveRow(icon: "book.pages", titleKey: "skills.title") { SkillsView() }
                }
                if state.showsRules {
                    archiveRow(icon: "text.badge.checkmark", titleKey: "learning.rulesTitle") { RulesView() }
                }
                archiveRow(icon: "av.remote.fill", titleKey: "tabs.robot") { RobotView() }
            }
        }
    }

    /// The rest: the browser, suggestions, the account (linking the robot, deleting the
    /// account: Apple wants deletion easy to reach, so it stays on this screen), developer.
    private var advancedCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                if state.showsBrowser {
                    archiveRow(icon: "safari", titleKey: "browser.title") { BrowserView() }
                }
                if state.showsSuggestions {
                    archiveRow(icon: "lightbulb", titleKey: "learning.suggestionsTitle") { SuggestionsView() }
                }
                archiveRow(icon: "person.crop.circle.badge.xmark",
                           titleKey: "account.title") { AccountView() }
                if state.showsDeveloper {
                    archiveRow(icon: "hammer.fill", titleKey: "developer.title") { DeveloperView() }
                }
            }
        }
    }

    /// A group's name above its cards.
    private func sectionTitle(_ key: String) -> some View {
        Text(lang.s(key))
            .font(Theme.Typography.caption.weight(.semibold))
            .foregroundColor(Theme.Colors.tertiaryText)
            .textCase(.uppercase)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, Theme.Spacing.sm)
            .accessibilityAddTraits(.isHeader)
    }

    private var notificationsCard: some View {
        SandyCard {
            archiveRow(icon: "bell.badge.fill", titleKey: "settings.notifications") {
                NotificationSettingsView()
            }
        }
    }

    /// Support, and the privacy and terms pages (AppLinks: «soon» until they are set).
    private var helpCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                archiveRow(icon: "bubble.left.and.text.bubble.right.fill", titleKey: "settings.support") {
                    SupportView()
                }
                linkRow(icon: "hand.raised.fill", titleKey: "settings.privacy", link: AppLinks.privacyPolicy)
                linkRow(icon: "doc.plaintext.fill", titleKey: "settings.terms", link: AppLinks.terms)
            }
        }
    }

    @ViewBuilder
    private func linkRow(icon: String, titleKey: String, link: String) -> some View {
        let label = HStack(spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.accent)
                .frame(width: 28)
            Text(lang.s(titleKey))
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer(minLength: 0)
            if AppLinks.url(link) == nil {
                Text(lang.s("settings.soon"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
            } else {
                Image(systemName: "arrow.up.forward")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
        }
        .padding(.vertical, Theme.Spacing.xs)
        if let url = AppLinks.url(link) {
            Link(destination: url) { label }.buttonStyle(.plain)
        } else {
            label.accessibilityElement(children: .combine)
        }
    }

    /// صف أرشيف — أيقونة + عنوان + chevron، يفتح وجهته كدفعة.
    @ViewBuilder
    private func archiveRow<Destination: View>(
        icon: String, titleKey: String,
        @ViewBuilder destination: @escaping () -> Destination
    ) -> some View {
        NavigationLink {
            destination()
        } label: {
            HStack(spacing: Theme.Spacing.md) {
                Image(systemName: icon)
                    .scaledFont(Theme.Icon.md, weight: .semibold)
                    .foregroundColor(Theme.Colors.accent)
                    .frame(width: 28)
                Text(lang.s(titleKey))
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                Image(systemName: "chevron.forward")
                    .scaledFont(Theme.Icon.sm, weight: .semibold)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            .padding(.vertical, Theme.Spacing.xs)
        }
        .buttonStyle(.plain)
    }

    // MARK: - الترويسة الدافئة

    private var header: some View {
        VStack(spacing: Theme.Spacing.md) {
            VStack(spacing: Theme.Spacing.xs) {
                Text(displayName)
                    .font(Theme.Typography.largeTitle)
                    .foregroundColor(Theme.Colors.primaryText)
                    .multilineTextAlignment(.center)

                Text(lang.s("profile.subtitle"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .multilineTextAlignment(.center)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.lg)
    }

    // MARK: - بطاقة الاسم المفضّل

    private var preferredNameCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                SectionHeader(title: lang.s("profile.preferredName"))
                Text(displayName)
                    .font(Theme.Typography.title)
                    .foregroundColor(Theme.Colors.accentDeep)
            }
        }
    }

    // MARK: - بطاقة الاهتمامات

    private var interestsCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                SectionHeader(title: lang.s("profile.interests"))
                if interests.isEmpty {
                    SandyNotice(lang.s("profile.interestsEmpty"),
                                kind: .info)
                } else {
                    ChipFlow(items: interests) { item in
                        InterestChip(text: item, appeared: appeared)
                    }
                }
            }
        }
    }

    // MARK: - بطاقة اللغة

    private var languageCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                SectionHeader(title: lang.s("common.language"))
                LanguageToggle()
            }
        }
    }

    /// The mic and notifications: allowed or off, with the way to Settings when off.
    private var permissionsCard: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                SectionHeader(title: lang.s("permissions.title"))
                permissionRow(icon: "mic.fill", titleKey: "permissions.mic", off: permissions.micDenied)
                permissionRow(icon: "bell.fill", titleKey: "permissions.notifications",
                              off: permissions.notificationsDenied)
                PermissionCard(kind: .mic)
                PermissionCard(kind: .notifications)
            }
        }
        .task { await permissions.refresh() }
    }

    private func permissionRow(icon: String, titleKey: String, off: Bool) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: icon)
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.accent)
                .frame(width: 28)
            Text(lang.s(titleKey))
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
            Spacer(minLength: 0)
            Text(lang.s(off ? "permissions.off" : "permissions.allowed"))
                .font(Theme.Typography.caption)
                .foregroundColor(off ? Theme.Colors.warn : Theme.Colors.success)
        }
        .padding(.vertical, Theme.Spacing.xs)
    }

    // MARK: - الأزرار

    private var editButton: some View {
        SandyButton(title: lang.s("profile.edit"), systemImage: "pencil",
                    style: .primary, fillWidth: true) {
            showEdit = true
        }
    }

    private var signOutButton: some View {
        SandyButton(title: lang.s("profile.signOut"), systemImage: "rectangle.portrait.and.arrow.right",
                    style: .secondary, fillWidth: true) {
            confirmSignOut = true
        }
        .padding(.top, Theme.Spacing.xs)
        .confirmationDialog(lang.s("profile.signOutAsk"), isPresented: $confirmSignOut,
                            titleVisibility: .visible) {
            Button(lang.s("profile.signOut"), role: .destructive) {
                // Unsent changes go first; whatever is still waiting is warned about.
                Task {
                    if await state.sendUnsent() { state.signOut() } else { warnUnsent = true }
                }
            }
            Button(lang.s("profile.signOutCancel"), role: .cancel) {}
        }
        .alert(lang.s("profile.signOutUnsent"), isPresented: $warnUnsent) {
            Button(lang.s("profile.signOutAnyway"), role: .destructive) { state.signOut() }
            Button(lang.s("profile.signOutCancel"), role: .cancel) {}
        } message: {
            Text(lang.s("profile.signOutUnsentNote"))
        }
    }
}

// MARK: - شارة اهتمام (للعرض) — تطلع بحركة لطيفة

/// شارة اهتمام بنكهة مرجانية ساندي، تظهر بنعومة عند الدخول.
private struct InterestChip: View {
    let text: String
    let appeared: Bool

    var body: some View {
        Text(text)
            .font(Theme.Typography.callout)
            .foregroundColor(Theme.Colors.accentDeep)
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .background(Theme.Colors.accent.opacity(0.14))
            .clipShape(Capsule())
            .overlay(Capsule().stroke(Theme.Colors.accent.opacity(0.25), lineWidth: 1))
            .scaleEffect(appeared ? 1 : 0.6)
            .opacity(appeared ? 1 : 0)
            .animation(Animation.spring(response: 0.5, dampingFraction: 0.7).reduced, value: appeared)
    }
}

// MARK: - تخطيط ملتفّ للشارات (iOS 16: حساب يدوي للأسطر)

/// يلفّ العناصر على أكثر من سطر حسب العرض المتاح — بديل خفيف عن FlowLayout
/// (المتوفّر بـ iOS 16). يقيس عرض الحاوية ويوزّع الشارات يدويًا.
private struct ChipFlow<Item: Hashable, Content: View>: View {
    let items: [Item]
    let content: (Item) -> Content

    @State private var totalHeight: CGFloat = 0

    var body: some View {
        GeometryReader { geo in
            generate(in: geo)
        }
        .frame(height: totalHeight)
    }

    private func generate(in geo: GeometryProxy) -> some View {
        var x: CGFloat = 0
        var y: CGFloat = 0

        return ZStack(alignment: .topLeading) {
            ForEach(Array(items.enumerated()), id: \.offset) { index, item in
                content(item)
                    .alignmentGuide(.leading) { dimension in
                        if abs(x - dimension.width) > geo.size.width {
                            x = 0
                            y -= dimension.height + Theme.Spacing.sm
                        }
                        let result = x
                        if index == items.count - 1 {
                            x = 0
                        } else {
                            x -= dimension.width + Theme.Spacing.sm
                        }
                        return result
                    }
                    .alignmentGuide(.top) { _ in
                        let result = y
                        if index == items.count - 1 {
                            y = 0
                        }
                        return result
                    }
            }
        }
        .background(heightReader)
    }

    private var heightReader: some View {
        GeometryReader { geo -> Color in
            DispatchQueue.main.async {
                if totalHeight != geo.size.height {
                    totalHeight = geo.size.height
                }
            }
            return Color.clear
        }
    }
}

// MARK: - شيت تعديل الملف

/// شيت تعديل: الاسم المفضّل + الاهتمامات (إضافة/حذف بشارات). الحفظ async،
/// والفشل يطلع كـ SandyNotice ودّي (مو سطر أحمر). النجاح يقفل الشيت.
private struct EditProfileSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    /// يستقبل (الاسم المفضّل، الاهتمامات) ويرمي عند الفشل.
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

    private var canAdd: Bool {
        !newInterest.trimmingCharacters(in: .whitespaces).isEmpty
    }

    var body: some View {
        NavigationStack {
            ZStack {
                SandyBackground()

                ScrollView {
                    VStack(spacing: Theme.Spacing.lg) {
                        nameSection
                        interestsSection
                        if !errorMessage.isEmpty {
                            SandyNotice(errorMessage, kind: .gentleWarning)
                                .transition(.opacity.combined(with: .move(edge: .top)))
                        }
                    }
                    .padding(Theme.Spacing.md)
                }
            }
            .navigationTitle(lang.s("profile.edit"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("common.cancel")) { dismiss() }
                        .disabled(saving)
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button(lang.s("common.save")) { save() }
                        .font(Theme.Typography.button)
                        .disabled(saving)
                }
            }
        }
    }

    // MARK: أقسام الشيت

    private var nameSection: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                SectionHeader(title: lang.s("profile.preferredNameEdit"))
                TextField(lang.s("profile.namePlaceholder"), text: $preferredName)
                    .font(Theme.Typography.body)
                    .padding(Theme.Spacing.md)
                    .background(Theme.Colors.surface)
                    .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
                    .disabled(saving)
            }
        }
    }

    private var interestsSection: some View {
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                SectionHeader(title: lang.s("profile.interests"))

                if interests.isEmpty {
                    Text(lang.s("profile.interestsHint"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                } else {
                    ChipFlow(items: interests) { item in
                        EditableChip(text: item) { remove(item) }
                    }
                }

                HStack(spacing: Theme.Spacing.sm) {
                    TextField(lang.s("profile.addInterest"), text: $newInterest)
                        .font(Theme.Typography.body)
                        .focused($addFieldFocused)
                        .submitLabel(.done)
                        .onSubmit { addInterest() }
                        .padding(Theme.Spacing.md)
                        .background(Theme.Colors.surface)
                        .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))
                        .disabled(saving)

                    Button {
                        addInterest()
                    } label: {
                        Image(systemName: "plus.circle.fill")
                            .accessibilityLabel(LanguageManager.shared.s("a11y.add"))
                            .scaledFont(Theme.Icon.lg)
                            .foregroundColor(canAdd ? Theme.Colors.accent : Theme.Colors.tertiaryText)
                    }
                    .buttonStyle(.plain)
                    .disabled(!canAdd || saving)
                }
            }
        }
    }

    // MARK: منطق

    private func addInterest() {
        let item = newInterest.trimmingCharacters(in: .whitespaces)
        guard !item.isEmpty, !interests.contains(item) else {
            newInterest = ""
            return
        }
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
        saving = true
        withAnimation { errorMessage = "" }
        let name = preferredName.trimmingCharacters(in: .whitespaces)
        let cleaned = interests
        Task {
            do {
                try await onSave(name, cleaned)
                dismiss()
            } catch {
                withAnimation {
                    errorMessage = lang.s("profile.saveFailed")
                }
            }
            saving = false
        }
    }
}

// MARK: - شارة قابلة للحذف (داخل الشيت)

/// شارة اهتمام فيها زر حذف صغير — للاستعمال داخل شيت التعديل.
private struct EditableChip: View {
    let text: String
    let onDelete: () -> Void

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Text(text)
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.accentDeep)
            Button(action: onDelete) {
                Image(systemName: "xmark.circle.fill")
                    .accessibilityLabel(LanguageManager.shared.s("a11y.removeInterest"))
                    .scaledFont(Theme.Icon.sm)
                    .foregroundColor(Theme.Colors.accentDeep.opacity(0.6))
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.sm)
        .background(Theme.Colors.accent.opacity(0.14))
        .clipShape(Capsule())
        .overlay(Capsule().stroke(Theme.Colors.accent.opacity(0.25), lineWidth: 1))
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
        SandyCard {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                SectionHeader(title: lang.s("profile.display"))

                Picker(lang.s("profile.display.appearance"), selection: $display.appearance) {
                    Text(lang.s("profile.display.system")).tag(DisplaySettings.Appearance.system)
                    Text(lang.s("profile.display.light")).tag(DisplaySettings.Appearance.light)
                    Text(lang.s("profile.display.dark")).tag(DisplaySettings.Appearance.dark)
                }
                .pickerStyle(.segmented)

                slider(titleKey: "profile.display.text", icon: "textformat.size",
                       value: textStep,
                       range: Double(DisplaySettings.textSteps.lowerBound)...Double(DisplaySettings.textSteps.upperBound),
                       step: 1, valueText: stepText)
                slider(titleKey: "profile.display.elements", icon: "square.resize",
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

    private func slider(titleKey: String, icon: String, value: Binding<Double>,
                        range: ClosedRange<Double>, step: Double, valueText: String) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            HStack {
                Label(lang.s(titleKey), systemImage: icon)
                    .font(Theme.Typography.callout)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer()
                Text(valueText)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            Slider(value: value, in: range, step: step)
                .tint(Theme.Colors.accent)
                .accessibilityLabel(lang.s(titleKey))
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
        .sandyCard(.info)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("profile.display.preview"))
    }
}
