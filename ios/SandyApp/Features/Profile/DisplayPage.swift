import SwiftUI

// MARK: - العرض

/// Text size and element size on top of the device's settings. Every change is saved and applied at
/// once; the preview shows it here.
struct DisplayPage: View {
    @EnvironmentObject var lang: LanguageManager
    @Bindable private var display = DisplaySettings.shared

    private var textStep: Binding<Double> {
        Binding(get: { Double(display.textStep) }, set: { display.textStep = Int($0.rounded()) })
    }

    var body: some View {
        ScrollView { sizes.padding(Theme.Spacing.lg) }
            .background(SandyBackground())
            .navigationTitle(lang.s("profile.display"))
    }

    private var sizes: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
            preview
            SandySlider(title: lang.s("profile.display.text"), value: stepText, level: textStep,
                        range: Double(DisplaySettings.textSteps.lowerBound)
                            ... Double(DisplaySettings.textSteps.upperBound),
                        step: 1)
            SandySlider(title: lang.s("profile.display.elements"),
                        value: display.elementScale.formatted(.percent.precision(.fractionLength(0))
                            .locale(AppLocale.current)),
                        level: $display.elementScale, range: DisplaySettings.elementRange, step: 0.05)
            if display.textStep != 0 || display.elementScale != 1 {
                Button(lang.s("profile.display.reset")) {
                    withAnimation {
                        display.textStep = 0
                        display.elementScale = 1
                    }
                }
                .buttonStyle(.sandyLink)
            }
        }
    }

    private var stepText: String {
        display.textStep == 0 ? lang.s("profile.display.deviceSize")
            : (display.textStep > 0 ? "+" : "−") + AppLocale.number(abs(display.textStep))
    }

    /// What a title and a row look like with these settings.
    private var preview: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(lang.s("profile.display.previewTitle"))
                .font(Theme.Typography.heading)
                .foregroundColor(Theme.Colors.eye)
            Text(lang.s("profile.display.previewBody"))
                .foregroundColor(Theme.Colors.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardSurface()
        .accessibilityElement(children: .combine)
        .accessibilityLabel(lang.s("profile.display.preview"))
    }
}
