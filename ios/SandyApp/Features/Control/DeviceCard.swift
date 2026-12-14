import SwiftUI

/// بطاقة جهاز واحد: ترويسة (اسم + غرفة + حالة الاتصال) + أداة التحكّم المناسبة
/// لنوعه. النقر المطوّل/القائمة السياقية تفتح التعديل أو الحذف.
struct DeviceCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let device: DeviceItem
    @ObservedObject var store: DevicesStore
    @State private var draftText = ""
    /// False inside a sheet that is already the card (a device's detail): no card of its own.
    var chrome = true
    /// A robot part's long press renames it, in a bubble.
    @State private var renaming: DeviceItem?

    /// قيمة شريط الإضاءة المحلّية (نحرّكها بسلاسة قبل ما نرسل عند الإفلات).
    @State private var sliderValue: Double = 0
    /// A finger is on the slider: a refresh must not move it from under it.
    @State private var dragging = false
    /// تعلّم زر أشعة جديد (الاسم + فتح التنبيه).
    @State private var showLearn = false
    @State private var learnButtonName = ""

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            if chrome { header }
            controlWidget
        }
        .modifier(CardChrome(on: chrome))
        .contextMenu {
            if chrome && !store.demo && DevicesStore.isRobotPart(device) {
                Button { renaming = device } label: {
                    Label(lang.s("control.node.rename"), systemImage: "pencil")
                }
            }
        }
        .bubble(item: $renaming) { part, close in
            RenameCard(heading: lang.s("control.node.rename"), placeholder: part.label,
                       current: part.label, dismiss: close) { label in
                Task { try? await store.rename(api: state.api, device: part, label: label) }
            }
        }
        .onAppear { sliderValue = Double(Int(device.state) ?? device.dimmerMin) }
        .onChange(of: device.state) { _, state in
            sliderValue = Self.sliderLevel(state: state, min: device.dimmerMin,
                                           current: sliderValue, dragging: dragging)
        }
    }

    /// Where the slider stands for a new state: the device's level, unless a finger is on it
    /// or the state is not a level.
    static func sliderLevel(state: String, min: Int, current: Double, dragging: Bool) -> Double {
        guard !dragging, let level = Int(state) else { return current }
        return Double(max(level, min))
    }

    private var header: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: iconForType(device.controlType))
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.accent)
                .frame(width: 38, height: 38)
                .background(Theme.Colors.accent.opacity(0.14))
                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous))

            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(device.label)
                    .font(Theme.Typography.headline)
                    .foregroundColor(Theme.Colors.primaryText)
                onlineLabel
            }
            Spacer(minLength: 0)
        }
    }

    private var onlineLabel: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Circle()
                .fill(device.online ? Theme.Colors.success : Theme.Colors.tertiaryText)
                .frame(width: 7, height: 7)
            Text(device.online ? lang.s("control.online") : lang.s("control.offline"))
                .font(Theme.Typography.caption)
                .foregroundColor(device.online ? Theme.Colors.success : Theme.Colors.tertiaryText)
        }
    }

    // ── أداة التحكّم حسب النوع ──
    @ViewBuilder
    private var controlWidget: some View {
        if !device.transport.isSupported {
            unsupportedWidget
        } else {
            typedWidget
        }
    }

    @ViewBuilder
    private var typedWidget: some View {
        switch device.controlType {
        case "switch":  switchWidget
        case "dimmer":  dimmerWidget
        case "cover":   coverWidget
        case "media":   mediaWidget
        case "enum":    enumWidget
        case "ir":      irWidget
        case "text":    textWidget
        default:        unknownWidget
        }
    }

    // switch — تبديل on/off.
    private var switchWidget: some View {
        let isOn = device.state == "on"
        return Toggle(isOn: Binding(
            get: { isOn },
            set: { store.control(api: state.api, device: device, action: $0 ? "on" : "off") }
        )) {
            Text(isOn ? lang.s("control.action.on") : lang.s("control.action.off"))
                .font(Theme.Typography.callout)
                .foregroundColor(Theme.Colors.secondaryText)
        }
        .tint(Theme.Colors.accent)
        .disabled(store.demo)
    }

    // dimmer — تبديل on/off + شريط قيمة (يُرسل set عند الإفلات).
    private var dimmerWidget: some View {
        let isOn = device.state != "off" && device.state != "0" && !device.state.isEmpty
        return VStack(spacing: Theme.Spacing.sm) {
            if !device.levelsOnly {
                Toggle(isOn: Binding(
                    get: { isOn },
                    set: { store.control(api: state.api, device: device, action: $0 ? "on" : "off") }
                )) {
                    Text(isOn ? lang.s("control.action.on") : lang.s("control.action.off"))
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                .tint(Theme.Colors.accent)
                .disabled(store.demo)
            }

            HStack(spacing: Theme.Spacing.sm) {
                Text(lang.s(dimmerLabelKey))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
                Slider(value: $sliderValue,
                       in: Double(device.dimmerMin)...Double(device.dimmerMax),
                       step: 1,
                       onEditingChanged: { editing in
                           dragging = editing
                           // نرسل فقط عند انتهاء السحب — تفادي وابل طلبات.
                           if !editing {
                               store.control(api: state.api, device: device,
                                             action: "set", value: String(Int(sliderValue)))
                           }
                       })
                    .tint(Theme.Colors.accent)
                    .disabled(store.demo)
                Text(dimmerValueText)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .monospacedDigit()
                    .contentTransition(.numericText())
                    .frame(minWidth: 44, alignment: .trailing)
            }
        }
    }

    // cover — افتح/سكّر/وقّف.
    private var coverWidget: some View {
        HStack(spacing: Theme.Spacing.sm) {
            controlButton(lang.s("control.action.open"), "arrow.up.to.line") {
                store.control(api: state.api, device: device, action: "open")
            }
            controlButton(lang.s("control.action.stop"), "stop.fill") {
                store.control(api: state.api, device: device, action: "stop")
            }
            controlButton(lang.s("control.action.close"), "arrow.down.to.line") {
                store.control(api: state.api, device: device, action: "close")
            }
        }
    }

    // media — شغّل/ثبّت/طفّي.
    private var mediaWidget: some View {
        HStack(spacing: Theme.Spacing.sm) {
            controlButton(lang.s("control.action.play"), "play.fill") {
                store.control(api: state.api, device: device, action: "on")
            }
            controlButton(lang.s("control.action.pause"), "pause.fill") {
                store.control(api: state.api, device: device, action: "pause")
            }
            controlButton(lang.s("control.action.off"), "power") {
                store.control(api: state.api, device: device, action: "off")
            }
        }
    }

    // enum — قائمة بخيارات meta.values (set + القيمة).
    @ViewBuilder
    private var enumWidget: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            choicePicker
            momentaryButtons
        }
    }

    /// One-shot commands: every tap sends, even the same one twice.
    @ViewBuilder
    private var momentaryButtons: some View {
        let values = device.momentaryValues
        if values.count > 4 {
            Menu {
                ForEach(values, id: \.self) { v in
                    Button(v) { store.control(api: state.api, device: device, action: "set", value: v) }
                }
            } label: {
                Label(lang.s("control.device.play"), systemImage: "play.circle")
            }
            .disabled(store.demo)
        } else if !values.isEmpty {
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(values, id: \.self) { v in
                    Button(v) { store.control(api: state.api, device: device, action: "set", value: v) }
                        .buttonStyle(.bordered)
                }
            }
            .disabled(store.demo)
        }
    }

    @ViewBuilder
    private var choicePicker: some View {
        if device.choiceValues.isEmpty {
            EmptyView()
        } else {
            // segmented لو الخيارات قليلة، وإلا قائمة منسدلة. نفصل الفرعين لأن
            // نمطي الـ Picker نوعان مختلفان لا يتوحّدان بمعامل شرطي واحد.
            // المطابقة بلا حساسية لحالة الأحرف.
            //
            // الخادم بيخزّن القيمة بحروف صغيرة (`vga`)، والقائمة هون بحروف
            // كبيرة (`VGA`) زي ما الفيرموير بيسمّيها. فالقائمة كانت تدوّر ع
            // مطابق ما بتلاقيه، وترجع لأول خيار — أصغر دقّة بالقائمة.
            //
            // والنتيجة إنّ المالك يختار دقّة عالية، **واللوح ينفّذها فعلًا**،
            // وبعدين يرجع للشاشة فيلاقيها رجعت لأدنى قيمة. فيعيد الاختيار،
            // فتنبعت من جديد. عرض بيكذب ع نفسه وبيخلّي الجهاز يبيّن معطّلًا
            // وهو منفّذ كل مرّة.
            let binding = Binding(
                get: {
                    let s = device.state
                    if s.isEmpty { return device.choiceValues.first ?? "" }
                    return device.choiceValues.first { $0.caseInsensitiveCompare(s) == .orderedSame }
                        ?? device.choiceValues.first ?? ""
                },
                set: { store.control(api: state.api, device: device, action: "set", value: $0) }
            )
            if device.choiceValues.count <= 3 {
                Picker("", selection: binding) {
                    ForEach(device.choiceValues, id: \.self) { v in Text(v).tag(v) }
                }
                .pickerStyle(.segmented)
                .disabled(store.demo)
            } else {
                Picker("", selection: binding) {
                    ForEach(device.choiceValues, id: \.self) { v in Text(v).tag(v) }
                }
                .pickerStyle(.menu)
                .disabled(store.demo)
            }
        }
    }

    // text — حقل حرّ + إرسال + إخفاء. للشاشة: اللي بتكتبه بيظهر ع وشها.
    //
    // مش قائمة خيارات لأنه اللي بينكتب ع وشها بتقرّره ساعتها إنت. وزرّ «شيله»
    // موجود بيّن جنبه لأنه الرسالة بتضل لحد ما تشيلها — وهاد مقصود: ملاحظة
    // بتختفي لحالها مش ملاحظة.
    @ViewBuilder
    private var textWidget: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(spacing: Theme.Spacing.sm) {
                TextField(device.textPlaceholder, text: $draftText, axis: .vertical)
                    .textFieldStyle(.roundedBorder)
                    .lineLimit(1...3)
                    .disabled(store.demo)
                    .submitLabel(.send)
                    .onSubmit { sendText() }

                Button { sendText() } label: {
                    Image(systemName: "paperplane.fill")
                        .scaledFont(Theme.Icon.md, weight: .semibold)
                        .foregroundColor(draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                         ? Theme.Colors.tertiaryText : Theme.Colors.accent)
                }
                .buttonStyle(.plain)
                .disabled(store.demo || draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .accessibilityLabel(lang.s("control.text.send"))
            }

            HStack(spacing: Theme.Spacing.md) {
                Button {
                    draftText = ""
                    Haptics.play(.selection)
                    store.control(api: state.api, device: device,
                                  action: "set", value: "dismiss")
                } label: {
                    Label(lang.s("control.text.dismiss"), systemImage: "face.smiling")
                        .font(Theme.Typography.callout)
                        .frame(minHeight: 44)
                }
                .buttonStyle(.bordered)
                .tint(Theme.Colors.accent)
                .disabled(store.demo)

                Spacer(minLength: 0)

                // العدّ بالبايتات مش بالحروف: العربي متعدّد البايتات، والحدّ ع
                // اللوح ٢٥٥ بايت. عدّ الحروف بيوهم إنه في مساحة وما فيش.
                Text("\(AppLocale.number(draftText.utf8.count))/\(AppLocale.number(device.textMaxBytes))")
                    .font(Theme.Typography.caption.monospacedDigit())
                    .foregroundColor(draftText.utf8.count > device.textMaxBytes
                                     ? Theme.Colors.danger : Theme.Colors.tertiaryText)
            }
        }
    }

    private func sendText() {
        let text = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, text.utf8.count <= device.textMaxBytes else { return }
        store.control(api: state.api, device: device, action: "set", value: text)
    }

    // نوع ما بيعرفه هاد الإصدار من التطبيق.
    //
    // كان `default: switchWidget` — يعني أي نوع جديد بيرسم مفتاح تشغيل/إطفاء.
    // وهاد بالضبط اللي صار مع الشاشة: ظهرت كمفتاح، وكل ضغطة بترجع لحالها لأن
    // اللوح ما بيفهم «on». مفتاح بيكذب أسوأ من سطر بيقول ما بعرف.
    // جهاز انحفظ بطريقة وصل انشالت (موضوع MQTT خام أو عنوان ويب): ما بيوصله أمر، فبدل
    // أداة تحكّم بتكذب، جملة بتقول هيك وزر يحذفه.
    private var unsupportedWidget: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(lang.s("control.device.unsupported"))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
            if !store.demo {
                Button(role: .destructive) { store.delete(api: state.api, device: device) } label: {
                    Label(lang.s("control.device.delete"), systemImage: "trash")
                        .font(Theme.Typography.callout)
                }
            }
        }
    }

    private var unknownWidget: some View {
        Text(String(format: lang.s("control.unknownType"), device.controlType))
            .font(Theme.Typography.caption)
            .foregroundColor(Theme.Colors.secondaryText)
    }

    // ir — أزرار من meta.buttons (send + اسم الزر) + تعلّم زر جديد عبر الوحدة.
    @ViewBuilder
    private var irWidget: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if device.irButtonNames.isEmpty {
                Text(lang.s("control.ir.noButtons"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: Theme.Spacing.sm)],
                          spacing: Theme.Spacing.sm) {
                    ForEach(device.irButtonNames, id: \.self) { name in
                        controlButton(name, "dot.radiowaves.left.and.right") {
                            store.control(api: state.api, device: device, action: "send", value: name)
                        }
                    }
                }
            }

            if store.learning {
                HStack(spacing: Theme.Spacing.sm) {
                    LoadingDots()
                    Text(lang.s("control.ir.learning"))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
            } else if !store.demo {
                Button { showLearn = true } label: {
                    Label(lang.s("control.ir.learnNew"), systemImage: "plus.circle")
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.accent)
                }
                .buttonStyle(.plain)
            }
        }
        .alert(lang.s("control.ir.learnNew"), isPresented: $showLearn) {
            TextField(lang.s("control.ir.learnPlaceholder"), text: $learnButtonName)
            Button(lang.s("control.ir.learnStart")) {
                store.learnIR(api: state.api, device: device, button: learnButtonName)
                learnButtonName = ""
            }
            Button(lang.s("common.cancel"), role: .cancel) { learnButtonName = "" }
        } message: {
            Text(lang.s("control.ir.learnAlertHint"))
        }
    }

    // زر تحكّم موحّد صغير (ثانوي).
    @ViewBuilder
    private func controlButton(_ title: String, _ icon: String,
                               action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: Theme.Spacing.xs) {
                Image(systemName: icon)
                    .scaledFont(Theme.Icon.md, weight: .semibold)
                Text(title)
                    .font(Theme.Typography.caption)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
            }
            .foregroundColor(Theme.Colors.accentDeep)
            .frame(maxWidth: .infinity)
            .padding(.vertical, Theme.Spacing.sm)
            .background {
                let shape = RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                ZStack {
                    shape.fill(.ultraThinMaterial)
                    shape.fill(Theme.Colors.accent.opacity(0.08))
                }
            }
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.control, style: .continuous)
                    .stroke(Theme.Colors.accent.opacity(0.35), lineWidth: 1)
            )
        }
        .buttonStyle(.plain)
        .disabled(store.demo)
    }

    /// A dimmer says what its number is: the neck an angle, a volume a level, only a light
    /// its brightness (every dimmer said «brightness» with a bulb, the neck and volume too).
    private var dimmerLabelKey: String {
        switch device.dimmerUnit {
        case "deg": return "control.dimmer.angle"
        case "percent": return "control.dimmer.percent"
        default: return "control.dimmer.level"
        }
    }

    private var dimmerValueText: String {
        let n = AppLocale.number(Int(sliderValue))
        switch device.dimmerUnit {
        case "deg": return n + "°"
        case "percent": return n + (lang.lang == .ar ? "٪" : "%")
        default: return n
        }
    }

    private func iconForType(_ type: String) -> String {
        switch type {
        case "switch": return "power"
        case "dimmer":
            switch device.dimmerUnit {
            case "deg": return "arrow.left.and.right.circle"
            case "percent": return "speaker.wave.2.fill"
            default: return "lightbulb.fill"
            }
        case "cover":  return "blinds.horizontal.closed"
        case "media":  return "music.note"
        case "enum":   return "slider.horizontal.3"
        case "ir":     return "dot.radiowaves.left.and.right"
        default:        return "switch.2"
        }
    }
}

/// The card's own background, left off when the card is the sheet.
private struct CardChrome: ViewModifier {
    let on: Bool
    func body(content: Content) -> some View {
        if on { content.sandyCard() } else { content }
    }
}
