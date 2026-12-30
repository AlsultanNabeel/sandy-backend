import SwiftUI

/// شاشة الاشتراك (المرحلة السابعة). تعرض المزايا + السعر + زر الشراء والاسترجاع.
///
/// تشتغل هلأ بدون حزمة RevenueCat: لو الشراء مش متاح (`purchasesAvailable == false`)
/// بتعرض ملاحظة لطيفة وبتعطّل الزر — وأول ما تُضاف الحزمة والمفتاح بيشتغل الشراء
/// بلا تعديل. لو المستخدم مشترك أصلًا بتعرض حالة الشكر.
struct PaywallView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var subs: SubscriptionManager
    @Environment(\.dismiss) private var dismiss

    private let features = ["paywall.feature.nudge", "paywall.feature.voice",
                            "paywall.feature.memory", "paywall.feature.tools"]

    var body: some View {
        StagePage(mood: "love", title: lang.s(subs.isSubscriber ? "paywall.subscribed" : "paywall.title"),
                  line: lang.s(subs.isSubscriber ? "paywall.subscribedSub" : "paywall.tagline")) {
            if !subs.isSubscriber {
                VStack(spacing: Theme.Spacing.sm) {
                    ForEach(features, id: \.self) { SandyRow(icon: "checkmark", title: lang.s($0)) }
                }
                purchase
            }
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button { dismiss() } label: { Image(systemName: "xmark").cornerButton() }
                    .accessibilityLabel(lang.s("common.close"))
            }
        }
        .task { await subs.refresh(api: state.api) }
    }

    private var purchase: some View {
        VStack(spacing: Theme.Spacing.sm) {
            // السعر من المتجر لو متوفّر، وإلا نص بديل.
            Text(subs.priceText.isEmpty ? lang.s("paywall.priceFallback") : subs.priceText)
                .font(Theme.Typography.answer)
                .foregroundColor(Theme.Colors.eye)
            SandyButton(title: lang.s("paywall.cta"), isLoading: subs.busy) {
                Task { await subs.purchase(api: state.api) }
            }
            .disabled(!subs.purchasesAvailable)
            if let error = subs.lastError { SandyNotice(error, kind: .gentleWarning) }
            if subs.purchasesAvailable {
                Button(lang.s("paywall.restore")) { Task { await subs.restore(api: state.api) } }
                    .buttonStyle(.sandyLink)
            } else {
                // الحزمة/المفتاح لسّا مش جاهزين — نطمّن المستخدم بدل زر ميت صامت.
                SandyNotice(lang.s("paywall.soon"), kind: .info)
            }
            QuietNote(lang.s("paywall.terms")).multilineTextAlignment(.center)
        }
    }
}
