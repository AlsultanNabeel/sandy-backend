import SwiftUI

// MARK: - العرض

/// Text size and element size on top of the device's settings, and light / dark /
/// automatic. Every change is saved and applied at once; the preview shows it here.
struct DisplayCard: View {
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
