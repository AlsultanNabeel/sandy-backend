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
        NavigationLink { CurrencyPage() } label: {
            SandyRow(icon: "banknote", title: lang.s("settings.currency"), value: Self.name(life.stats.currency ?? ""))
        }
        .buttonStyle(.row)
        .task { await life.load(api: state.api) }
    }
}

/// Every currency, the chosen one ticked.
private struct CurrencyPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared

    var body: some View {
        let chosen = life.stats.currency ?? ""
        SandyList {
            QuietNote(lang.s("settings.currencyNote"))
            SandyCard(icons: false) {
                ForEach([""] + CurrencyRow.choices(with: chosen), id: \.self) { code in
                    PickRow(title: CurrencyRow.name(code), picked: code == chosen) {
                        life.setCurrency(api: state.api, code)
                    }
                }
            }
        }
        .navigationTitle(lang.s("settings.currency"))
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
    }
}
