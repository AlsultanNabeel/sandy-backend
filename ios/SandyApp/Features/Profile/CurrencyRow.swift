import SwiftUI

/// The currency his spending is counted in, chosen in the settings and changed any time; until
/// he chooses, no expense is saved without asking. What he paid stays when it changes, and its value
/// is worked out again in the new one.
struct CurrencyRow: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared

    /// The ones with a name of ours, as the server calls them (`lang_receipts`); another, chosen
    /// by talk, is named by the phone.
    static let codes = ["ILS", "JOD", "EGP", "USD", "EUR", "GBP", "SAR", "QAR", "AED", "KWD", "TRY"]

    static func choices(with chosen: String) -> [String] {
        chosen.isEmpty || codes.contains(chosen) ? codes : codes + [chosen]
    }

    /// «٢٠ دولار», "20 US dollar".
    static func said(_ amount: Double, _ code: String) -> String {
        AppLocale.number(amount) + " " + name(code)
    }

    static func name(_ code: String) -> String {
        let lang = LanguageManager.shared
        if code.isEmpty { return lang.s("settings.currencyNone") }
        return codes.contains(code) ? lang.s("settings.currency." + code)
            : AppLocale.current.localizedString(forCurrencyCode: code) ?? code
    }

    var body: some View {
        let chosen = life.stats.currency ?? ""
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            HStack(spacing: Theme.Spacing.md) {
                Image(systemName: "banknote")
                    .scaledFont(Theme.Icon.md, weight: .semibold)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .frame(width: 28)
                    .accessibilityHidden(true)
                Text(lang.s("settings.currency"))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                Picker(lang.s("settings.currency"), selection: Binding(
                    get: { chosen }, set: { life.setCurrency(api: state.api, $0) })) {
                    Text(Self.name("")).tag("")
                    ForEach(Self.choices(with: chosen), id: \.self) { Text(Self.name($0)).tag($0) }
                }
                .labelsHidden()
                .tint(Theme.Colors.accent)
            }
            .frame(minHeight: 50)
            Text(lang.s("settings.currencyNote"))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.tertiaryText)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, 44)
                .padding(.bottom, Theme.Spacing.sm)
        }
        .task { await life.load(api: state.api) }
    }
}

/// What a new expense is paid in; nil is his own currency.
struct CurrencyMenu: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    @Binding var picked: String?

    var body: some View {
        let chosen = picked ?? life.stats.currency ?? ""
        Picker(lang.s("blocks.currency"), selection: Binding(
            get: { chosen }, set: { picked = $0.isEmpty ? nil : $0 })) {
            if chosen.isEmpty { Text(lang.s("blocks.currency")).tag("") }
            ForEach(CurrencyRow.choices(with: chosen), id: \.self) { Text(CurrencyRow.name($0)).tag($0) }
        }
        .labelsHidden()
        .tint(Theme.Colors.accent)
    }
}
