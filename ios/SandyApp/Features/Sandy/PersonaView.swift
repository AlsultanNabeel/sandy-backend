import SwiftUI

/// شاشة متقدّمة (داخل أرشيف الحساب): يختار المستخدم لهجة ساندي و/أو يكتب تعليمات
/// مخصّصة لأسلوبها. لو ما لمس شي، تضل ساندي بشخصيتها اللطيفة الافتراضية — هالشاشة
/// اختيارية بالكامل. هويتها الفلسطينية ثابتة دايماً ومش معروضة هون لأنها غير قابلة للتغيير.
struct PersonaView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @StateObject private var form = PersonaForm()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                QuietNote(lang.s("persona.intro"))
                Group {
                    dialect
                    replyLength
                    replyModel
                    ownWords
                }
                .disabled(!form.loaded)

                if form.savedNotice { SandyNotice(lang.s("persona.saved"), kind: .info) }
                if !form.errorKey.isEmpty { SandyNotice(lang.s(form.errorKey), kind: .gentleWarning) }
                buttons
            }
            .padding(Theme.Spacing.lg)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(SandyBackground())
        .navigationTitle(lang.s("persona.title"))
        .task { await form.load(api: state.api) }
    }

    @ViewBuilder
    private var buttons: some View {
        if form.loadFailed {
            // Nothing was read: saving now would write the defaults over what is kept.
            SandyButton(title: lang.s("common.retry"), isLoading: form.loading) {
                Task { await form.load(api: state.api) }
            }
        } else {
            VStack(spacing: Theme.Spacing.xs) {
                SandyButton(title: lang.s("persona.save"), isLoading: form.saving) { form.save(api: state.api) }
                if form.loaded && form.isHis {
                    Button(lang.s("persona.reset")) { form.reset(api: state.api) }
                        .buttonStyle(.sandyLink)
                }
            }
            .disabled(!form.canSave)
        }
    }

    @ViewBuilder
    private var dialect: some View {
        if lang.lang == .ar {
            CardGroup(title: lang.s("persona.dialectLabel"), note: lang.s("persona.dialectHint"), icons: false) {
                DialectRows(picked: Dialect(rawValue: form.dialect)) { form.dialect = $0.rawValue }
            }
        }
    }

    private var replyLength: some View {
        PageGroup(title: lang.s("persona.lengthLabel"), note: lang.s("persona.lengthHint")) {
            SandySegments(options: [("auto", lang.s("persona.lengthAuto")), ("short", lang.s("persona.lengthShort")),
                                    ("normal", lang.s("persona.lengthNormal")), ("long", lang.s("persona.lengthLong"))],
                          picked: $form.replyLength)
        }
    }

    private var replyModel: some View {
        PageGroup(title: lang.s("persona.modelLabel"), note: lang.s("persona.modelHint")) {
            SandySegments(options: [("auto", lang.s("persona.modelAuto")), ("big", lang.s("persona.modelBig"))],
                          picked: $form.replyModel)
        }
    }

    private var ownWords: some View {
        PageGroup(title: lang.s("persona.customLabel"), note: lang.s("persona.customHint")) {
            TextField(lang.s("persona.customPlaceholder"), text: $form.customInstructions, axis: .vertical)
                .lineLimit(4...10)
                .sandyField()
        }
    }
}

/// The five dialects, each with a line of its own, as it sounds. They mean nothing to an app in
/// English, so whoever shows them does so in Arabic only.
struct DialectRows: View {
    @EnvironmentObject var lang: LanguageManager
    let picked: Dialect?
    let pick: (Dialect) -> Void

    var body: some View {
        ForEach(Dialect.allCases, id: \.self) { dialect in
            PickRow(title: lang.s("persona.dialect.\(dialect.rawValue)"),
                    detail: lang.s("persona.dialectLine.\(dialect.rawValue)"),
                    picked: picked == dialect) { pick(dialect) }
        }
    }
}

/// What the persona screen holds. Nothing can be saved until the saved persona was read:
/// after a failed load the fields hold the defaults, and saving them wrote over the user's own.
@MainActor
final class PersonaForm: ObservableObject {
    @Published var dialect = Dialect.palestinian.rawValue
    @Published var customInstructions = ""
    @Published var replyModel = "auto"
    @Published var replyLength = "auto"
    @Published private(set) var loading = false
    @Published private(set) var loaded = false
    @Published private(set) var loadFailed = false
    @Published private(set) var saving = false
    @Published private(set) var savedNotice = false
    /// A localization key, empty when there is nothing to say.
    @Published private(set) var errorKey = ""

    var canSave: Bool { loaded && !saving }

    /// Something here is his own. In English the dialect is not shown, so it is no part of it.
    var isHis: Bool {
        !customInstructions.isEmpty || replyLength != "auto"
            || (AppLocale.isArabic && dialect != Dialect.palestinian.rawValue)
    }

    func load(api: APIClient) async {
        loading = true
        defer { loading = false }
        do {
            let persona = try await api.getPersona()
            dialect = persona.dialect
            customInstructions = persona.customInstructions
            replyModel = persona.replyModel
            replyLength = persona.replyLength
            loaded = true
            loadFailed = false
            errorKey = ""
        } catch {
            if !loaded { loadFailed = true }
            errorKey = "persona.loadError"
        }
    }

    func save(api: APIClient) {
        guard canSave else { return }
        saving = true
        withAnimation { errorKey = ""; savedNotice = false }
        Task {
            do {
                try await api.savePersona(dialect: dialect, customInstructions: customInstructions,
                                          replyModel: replyModel, replyLength: replyLength)
                withAnimation { savedNotice = true }
            } catch {
                withAnimation { errorKey = "persona.saveError" }
            }
            saving = false
        }
    }

    func reset(api: APIClient) {
        guard canSave else { return }
        if AppLocale.isArabic { dialect = Dialect.palestinian.rawValue }
        customInstructions = ""
        replyLength = "auto"
        save(api: api)
    }
}
