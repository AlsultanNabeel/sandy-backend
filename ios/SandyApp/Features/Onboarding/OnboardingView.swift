import SwiftUI
import UIKit
import AVFAudio
import UserNotifications

/// أول تشغيل: صفحات قصيرة — تعرّف على ساندي، بأي لهجة تحكي (بالعربي بس)، شو بتعمل، اسمك،
/// اهتماماتك، والأذونات وقت الحاجة. كل صفحة عن إشي واحد. العقد مع باقي التطبيق ما تغيّر: نحفظ الاسم والاهتمامات
/// عبر `saveOnboarding`، ثم `onboardingDoneCached = true` و`stage = .chat`.
///
/// التنقّل بأزرار (مش سحب) عن قصد: اتجاه اللغة مفروض من البيئة، والسحب داخل
/// الـ TabView بنمط الصفحات بيلخبط اتجاهه لما يختلف عن لغة الجهاز.
struct OnboardingView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @State private var page = 0
    @State private var forward = true
    @State private var preferredName = ""
    @State private var interests: [String] = []
    @State private var customInterest = ""
    @State var error = ""
    @State private var saving = false
    @State private var unsentDialect: Dialect?
    @State var notifStatus: PermissionState = .idle
    @State var micStatus: PermissionState = .idle
    @FocusState private var focused: Field?

    private enum Field { case name, custom }
    enum PermissionState { case idle, granted, denied, skipped }

    private enum Step { case welcome, dialect, features, name, interests, permissions }

    /// The dialect is asked of an app in Arabic only. The language is chosen on the first page,
    /// before it, so the pages after stay where they are.
    private var steps: [Step] {
        lang.lang == .ar ? [.welcome, .dialect, .features, .name, .interests, .permissions]
                         : [.welcome, .features, .name, .interests, .permissions]
    }
    private var step: Step { steps[min(page, steps.count - 1)] }
    private var namePage: Int { steps.firstIndex(of: .name) ?? 0 }

    private var trimmedName: String {
        preferredName.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    private var canAdvance: Bool { step != .name || !trimmedName.isEmpty }
    private var isLastPage: Bool { page == steps.count - 1 }

    var body: some View {
        pageContent
            .frame(maxWidth: 520)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .safeAreaInset(edge: .bottom) { bottomBar }
            .background(SandyBackground())
            .overlay(alignment: .top) { topBar }
            .dynamicTypeSize(...DynamicTypeSize.accessibility3)
            .task {
                await refreshNotifStatus()
                refreshMicStatus()
            }
            .onAppear(perform: resume)
            .onChange(of: draft) { _, new in new.save(userId: state.api.currentUserId) }
            // رجعنا من نافذة الإذن أو من الإعدادات → نحدّث حالة البطاقات.
            .onChange(of: scenePhase) { _, phase in
                guard phase == .active else { return }
                Task { await refreshNotifStatus() }
                refreshMicStatus()
            }
    }

    // MARK: - الشريط العلوي

    /// Back, and the language where he first meets her.
    private var topBar: some View {
        HStack {
            if page > 0 {
                Button(action: goBack) { Image(systemName: "chevron.backward").cornerButton() }
                    .buttonStyle(PressScale())
                    .accessibilityLabel(lang.s("onboarding.back"))
            }
            // On the right in both languages: she waves with a sign over her other side.
            if page == 0, lang.lang == .en { Spacer(minLength: 0) }
            if page == 0 { LanguageToggle().frame(width: 116) }
            if page > 0 || lang.lang == .ar { Spacer(minLength: 0) }
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: page)
    }

    // MARK: - الصفحات

    private var pageTransition: AnyTransition {
        .asymmetric(
            insertion: .move(edge: forward ? .trailing : .leading).combined(with: .opacity),
            removal: .opacity)
    }

    private var pageContent: some View {
        ZStack {
            switch step {
            case .welcome: welcomePage.transition(pageTransition)
            case .dialect: dialectPage.transition(pageTransition)
            case .features: featuresPage.transition(pageTransition)
            case .name: aboutHim.transition(pageTransition)
            case .interests: interestsPage.transition(pageTransition)
            case .permissions: permissionsPage.transition(pageTransition)
            }
        }
    }

    // ١ — تعرّف على ساندي
    private var welcomePage: some View {
        StagePage(mood: "happy", title: lang.s("onboarding.welcomeTitle"),
                  line: lang.s("onboarding.welcomeBody")) { EmptyView() }
    }

    // بأي لهجة: التطبيق بيصير يحكي فيها من أول ضغطة
    private var dialectPage: some View {
        choices("onboarding.dialectTitle", "onboarding.dialectBody") {
            VStack(spacing: Theme.Spacing.sm) { DialectRows(picked: lang.dialect, pick: speak) }
        }
    }

    /// A page of things to pick from: she steps aside, so all of them show at once.
    private func choices<Content: View>(_ title: String, _ line: String,
                                        @ViewBuilder of content: () -> Content) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    Text(lang.s(title))
                        .font(Theme.Typography.title)
                        .foregroundColor(Theme.Colors.eye)
                        .accessibilityAddTraits(.isHeader)
                    Text(lang.s(line)).foregroundColor(Theme.Colors.quiet)
                }
                content()
            }
            .padding(Theme.Spacing.lg)
            .padding(.top, Theme.Spacing.xl)
        }
        .scrollBounceBehavior(.basedOnSize)
        .scrollDismissesKeyboard(.interactively)
    }

    /// The words change at once; what did not reach the server now goes with the last page.
    private func speak(_ dialect: Dialect) {
        lang.setDialect(dialect)
        unsentDialect = dialect
        Task {
            try await state.api.saveDialect(dialect)
            if unsentDialect == dialect { unsentDialect = nil }
        }
    }

    // ٢ — شو بتعمل
    private var featuresPage: some View {
        StagePage(mood: "proud", title: lang.s("onboarding.featuresTitle")) {
            VStack(spacing: Theme.Spacing.md) {
                SandyRow(icon: "text.bubble", title: lang.s("onboarding.featChatTitle"),
                         detail: lang.s("onboarding.featChatBody"))
                SandyRow(icon: "calendar", title: lang.s("onboarding.featTasksTitle"),
                         detail: lang.s("onboarding.featTasksBody"))
                SandyRow(icon: "house", title: lang.s("onboarding.featRobotTitle"),
                         detail: lang.s("onboarding.featRobotBody"))
            }
        }
    }

    // ٣ — اسمك
    private var aboutHim: some View {
        StagePage(mood: "listening", title: lang.s("onboarding.nameLabel")) {
            TextField(lang.s("onboarding.namePlaceholder"), text: $preferredName)
                .textContentType(.givenName)
                .submitLabel(.next)
                .focused($focused, equals: .name)
                .onSubmit(goNext)
                .sandyField()
        }
        .scrollDismissesKeyboard(.interactively)
    }

    // ٤ — اهتماماتك
    private var suggestions: [String] { lang.list("onboarding.suggestions") }

    /// الاقتراحات + أي اهتمام مختار مش منها (مخصّص، أو من اللغة التانية).
    private var chipItems: [String] {
        suggestions + interests.filter { !suggestions.contains($0) }
    }

    private var interestsPage: some View {
        let nothing = customInterest.trimmingCharacters(in: .whitespaces).isEmpty
        return choices("onboarding.interestsLabel", "onboarding.interestsHint") {
            ChipWrap(spacing: Theme.Spacing.sm) {
                ForEach(chipItems, id: \.self) { item in
                    let on = interests.contains(item)
                    Button { toggle(item) } label: { Text(item).chip(on) }
                        .buttonStyle(PressScale())
                        .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            .animation(Animation.sandy.reduced, value: interests)
            HStack(spacing: Theme.Spacing.sm) {
                TextField(lang.s("onboarding.interestsPlaceholder"), text: $customInterest)
                    .submitLabel(.done)
                    .focused($focused, equals: .custom)
                    .onSubmit(addCustom)
                    .frame(minHeight: 44)
                Button(action: addCustom) { Image(systemName: "plus").roundButton(!nothing) }
                    .buttonStyle(PressScale())
                    .disabled(nothing)
                    .accessibilityLabel(lang.s("onboarding.add"))
            }
            .writingField(focused == .custom)
        }
    }

    private func toggle(_ item: String) {
        Haptics.play(.selection)
        if let i = interests.firstIndex(of: item) {
            interests.remove(at: i)
        } else {
            interests.append(item)
        }
    }

    /// يضيف اهتمامًا مخصّصًا (يقبل عدّة مفصولة بفاصلة عربية أو إنجليزية).
    private func addCustom() {
        let parts = customInterest
            .split(whereSeparator: { $0 == "," || $0 == "،" })
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        guard !parts.isEmpty else { return }
        for p in parts where !interests.contains(p) { interests.append(p) }
        customInterest = ""
        Haptics.play(.selection)
    }

    // MARK: - الشريط السفلي

    private var bottomBar: some View {
        VStack(spacing: Theme.Spacing.sm) {
            SandyButton(title: lang.s(isLastPage ? "onboarding.save" : "onboarding.next"), isLoading: saving,
                        action: goNext)
                .disabled(!canAdvance)
            if page < namePage {
                Button(lang.s("onboarding.skip"), action: skipToName).buttonStyle(.sandyLink)
            }
            pageDots.padding(.vertical, Theme.Spacing.sm)
        }
        .padding(.horizontal, Theme.Spacing.lg)
        .padding(.top, Theme.Spacing.sm)
        .frame(maxWidth: 520)
        .frame(maxWidth: .infinity)
        .background(SandyBackground())
    }

    private var pageDots: some View {
        HStack(spacing: Theme.Spacing.sm) {
            ForEach(steps.indices, id: \.self) { i in
                Capsule()
                    .fill(i == page ? Theme.Colors.rim : Theme.Colors.surface2)
                    .frame(width: i == page ? 24 : 8, height: 8)
            }
        }
        .animation(Animation.sandy.reduced, value: page)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("onboarding.progress"))
        .accessibilityValue("\(page + 1) / \(steps.count)")
    }

    // MARK: - التنقّل

    private func goNext() {
        guard canAdvance, !saving else { return }
        if isLastPage { save(); return }
        move(to: page + 1)
    }

    private func goBack() {
        guard page > 0 else { return }
        move(to: page - 1)
    }

    private func skipToName() { move(to: namePage) }

    private func move(to target: Int) {
        focused = nil
        forward = target > page
        Haptics.play(.selection)
        withAnimation(reduceMotion ? .easeInOut(duration: 0.2)
                                   : Animation.sandy) {
            page = target
        }
    }

    private var draft: OnboardingDraft {
        OnboardingDraft(page: page, name: preferredName, interests: interests)
    }

    /// Back where he was when the app was closed in the middle.
    private func resume() {
        guard let kept = OnboardingDraft.load(userId: state.api.currentUserId) else { return }
        page = min(max(kept.page, 0), steps.count - 1)
        preferredName = kept.name
        interests = kept.interests
    }

    // MARK: - الحفظ (نفس العقد)

    private func save() {
        saving = true; error = ""
        let name = trimmedName
        let chosen = interests
        Task {
            do {
                if let unsentDialect { try await state.api.saveDialect(unsentDialect) }
                // Through the app's state, so Today and the chat greet with it at once.
                try await state.saveProfile(preferredName: name, interests: chosen)
                OnboardingDraft.forget(userId: state.api.currentUserId)
                Haptics.play(.success)
                state.onboardingDoneCached = true
                state.stage = .chat
            } catch {
                Haptics.play(.failure)
                self.error = error.localizedDescription
            }
            saving = false
        }
    }
}
