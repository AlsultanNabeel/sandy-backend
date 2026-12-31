import SwiftUI

/// «بدون إنترنت — آخر نسخة محفوظة»:  `if store.offline { OfflineBanner() }`
struct OfflineBanner: View {
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Image(systemName: "wifi.slash")
                .symbol(12, weight: .semibold)
                .accessibilityHidden(true)
            Text(lang.s("common.offlineBanner"))
                .font(Theme.Typography.quiet)
        }
        .foregroundColor(Theme.Colors.warning)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
        .transition(.opacity.combined(with: .move(edge: .top)))
    }
}
