import PhotosUI
import SwiftUI

/// The parts the robot screen drives directly (owner, 14 Dec): her screen (words or a picture,
/// and «رجّعي الوش»), her neck as an angle on a half circle, her voice as a percent. The mics,
/// the speaker sweep and anything else her board declares are on the parts test.
enum RobotPart {
    static let head        = "sandy_head"
    static let screen      = "sandy_screen"
    static let volume      = "sandy_volume"
    static let micLeft     = "sandy_mic_left"
    static let micRight    = "sandy_mic_right"
    static let micLeftGain  = "sandy_mic_left_gain"
    static let micRightGain = "sandy_mic_right_gain"
    static let speakerTest = "sandy_speaker_test"
    static let newLook     = "sandy_new_look"

    /// What the robot screen itself shows: the face (moods, look and screen), the neck and the voice.
    static let onScreen: Set<String> = [SandyMood.Device.face, newLook, head, screen, volume]
}

/// Which of her two looks the robot's screen shows; off, the one she always had. Only a robot that
/// has both declares it.
struct RobotLookSwitch: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DevicesStore
    let device: DeviceItem
    let enabled: Bool

    var body: some View {
        Toggle(lang.s("robot.control.newLook"), isOn: Binding(
            get: { device.state == "on" },
            set: { on in
                Haptics.play(.selection)
                store.control(api: state.api, device: device, action: on ? "on" : "off")
            }))
            .font(Theme.Typography.callout)
            .foregroundColor(Theme.Colors.primaryText)
            .tint(Theme.Colors.accent)
            .frame(minHeight: 44)
            .disabled(!enabled)
    }
}

/// Words or a picture on her face, and the button that gives her face back.
struct RobotScreenControls: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DevicesStore
    let device: DeviceItem
    let enabled: Bool

    @State private var draft = ""
    @State private var picked: PhotosPickerItem?
    @State private var sendingImage = false
    @State private var imageNotice = ""

    private var text: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var tooLong: Bool { draft.utf8.count > device.textMaxBytes }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(spacing: Theme.Spacing.sm) {
                TextField(device.textPlaceholder.isEmpty ? lang.s("robot.control.screen.placeholder")
                                                         : device.textPlaceholder,
                          text: $draft, axis: .vertical)
                    .lineLimit(1...3)
                    .submitLabel(.send)
                    .onSubmit(send)
                    .sheetField()
                Button(action: send) {
                    Image(systemName: "arrow.up")
                        .scaledFont(16, weight: .bold)
                        .foregroundColor(Theme.Colors.onAccent)
                        .frame(width: 36, height: 36)
                        .background(Circle().fill(text.isEmpty || tooLong ? Theme.Colors.surface : Theme.Colors.accent))
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(PressScale())
                .disabled(text.isEmpty || tooLong)
                .accessibilityLabel(lang.s("control.text.send"))
            }
            if tooLong || draft.utf8.count > device.textMaxBytes * 3 / 4 {
                // Bytes, not letters: Arabic takes two each and her board takes 255.
                Text("\(AppLocale.number(draft.utf8.count))/\(AppLocale.number(device.textMaxBytes))")
                    .font(Theme.Typography.caption.monospacedDigit())
                    .foregroundColor(tooLong ? Theme.Colors.danger : Theme.Colors.tertiaryText)
            }
            HStack(spacing: Theme.Spacing.sm) {
                // PhotosPicker builds its label off the main actor: resolve first.
                let pickTitle = lang.s(sendingImage ? "robot.control.image.sending" : "robot.control.image.short")
                PhotosPicker(selection: $picked, matching: .images) {
                    Label(pickTitle, systemImage: "photo")
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.primaryText)
                        .padding(.horizontal, Theme.Spacing.md)
                        .frame(minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.surface))
                }
                .disabled(sendingImage)
                Button {
                    draft = ""
                    Haptics.play(.selection)
                    store.control(api: state.api, device: device, action: "set", value: "dismiss")
                } label: {
                    Label(lang.s("control.text.dismiss"), systemImage: "face.smiling")
                        .font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.primaryText)
                        .padding(.horizontal, Theme.Spacing.md)
                        .frame(minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.surface))
                }
                .buttonStyle(PressScale())
            }
            if !imageNotice.isEmpty {
                Text(imageNotice)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.warn)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .disabled(!enabled)
        .onChange(of: picked) { _, item in Task { await upload(item) } }
    }

    private func send() {
        guard !text.isEmpty, !tooLong else { return }
        Haptics.play(.send)
        store.control(api: state.api, device: device, action: "set", value: text)
    }

    private func upload(_ item: PhotosPickerItem?) async {
        guard let item else { return }
        sendingImage = true
        imageNotice = ""
        defer { sendingImage = false; picked = nil }
        do {
            // A small JPEG made here: an iPhone photo is HEIC (the server cannot open it) and
            // full size is past its 8 MB; the screen is 240 px, so 480 is plenty.
            guard let data = try await item.loadTransferable(type: Data.self),
                  let jpeg = await ImageDownscale.smaller(data, maxPixel: 480) else {
                imageNotice = lang.s("robot.control.image.unreadable")
                return
            }
            try await state.api.sendDeviceImage(name: device.name, jpegData: jpeg)
            Haptics.play(.success)
        } catch {
            // It goes in twenty pieces: one lost breaks it, and saying so beats silence.
            imageNotice = lang.s("robot.control.image.failed")
        }
    }
}

/// Her neck as an angle on a half circle (meta.unit "deg", 0 to 180, 90 the middle), with
/// left, middle and right as chips. Drawn left to right in both languages: it is her head.
struct NeckDial: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DevicesStore
    let device: DeviceItem
    let enabled: Bool

    @State private var angle: Double = 90
    @State private var dragging = false

    private var low: Double { Double(device.dimmerMin) }
    private var high: Double { Double(device.dimmerMax) }
    private var middle: Double { (low + high) / 2 }

    /// Left, middle, right: a quarter of the way in from each end (the board's own
    /// look_left / look_right turn 45 degrees).
    var presets: [(key: String, value: Double)] {
        let quarter = (high - low) / 4
        return [("robot.neck.left", low + quarter), ("robot.neck.middle", middle), ("robot.neck.right", high - quarter)]
    }

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            dial
                .frame(height: 132)
                .frame(maxWidth: 280)
            HStack(spacing: Theme.Spacing.sm) {
                ForEach(presets, id: \.key) { preset in
                    let on = abs(angle - preset.value) < 1
                    Button {
                        Haptics.play(.selection)
                        withAnimation(Animation.spring(response: 0.4, dampingFraction: 0.8).reduced) {
                            angle = preset.value
                        }
                        commit()
                    } label: {
                        Text(lang.s(preset.key))
                            .font(Theme.Typography.callout)
                            .foregroundColor(on ? Theme.Colors.onAccent : Theme.Colors.primaryText)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .background(Capsule().fill(on ? Theme.Colors.accent : Theme.Colors.surface))
                    }
                    .buttonStyle(PressScale())
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            .environment(\.layoutDirection, .leftToRight)
        }
        .frame(maxWidth: .infinity)
        .disabled(!enabled)
        .onAppear { angle = Self.level(device.state, fallback: middle) }
        .onChange(of: device.state) { _, new in
            if !dragging { angle = Self.level(new, fallback: angle) }
        }
    }

    static func level(_ state: String, fallback: Double) -> Double {
        Int(state).map(Double.init) ?? fallback
    }

    /// The word for where the head is: left, middle or right of the middle.
    func side(_ value: Double) -> String {
        if abs(value - middle) < 8 { return lang.s("robot.neck.middle") }
        return lang.s(value < middle ? "robot.neck.left" : "robot.neck.right")
    }

    private var dial: some View {
        GeometryReader { geo in
            let radius = min(geo.size.width / 2, geo.size.height) - 16
            let centre = CGPoint(x: geo.size.width / 2, y: geo.size.height - 4)
            let span = max(high - low, 1)
            // Low angles to the left: 0 is far left, the top is the middle.
            let theta = Double.pi * (1 - (angle - low) / span)
            let knob = CGPoint(x: centre.x + radius * cos(theta), y: centre.y - radius * sin(theta))
            ZStack {
                Path { p in
                    p.addArc(center: centre, radius: radius, startAngle: .degrees(180), endAngle: .degrees(0),
                             clockwise: false)
                }
                .stroke(Theme.Colors.surface, style: StrokeStyle(lineWidth: 10, lineCap: .round))
                Path { p in
                    // From under the number out to the knob, so it never crosses the words.
                    p.move(to: CGPoint(x: centre.x + radius * 0.62 * cos(theta),
                                       y: centre.y - radius * 0.62 * sin(theta)))
                    p.addLine(to: knob)
                }
                .stroke(Theme.Colors.accent.opacity(0.5), style: StrokeStyle(lineWidth: 2, lineCap: .round))
                Circle()
                    .fill(Theme.Colors.accent)
                    .frame(width: 26, height: 26)
                    .position(knob)
                VStack(spacing: 0) {
                    Text(AppLocale.number(Int(angle.rounded())) + "°")
                        .scaledFont(30, weight: .bold, design: .rounded, relativeTo: .title1)
                        .foregroundColor(Theme.Colors.primaryText)
                        .monospacedDigit()
                        .contentTransition(.numericText())
                    Text(side(angle))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                .position(x: centre.x, y: centre.y - radius * 0.3)
            }
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0)
                .onChanged { g in
                    dragging = true
                    let dx = g.location.x - centre.x
                    let dy = max(centre.y - g.location.y, 0)
                    let t = atan2(dy, dx)  // 0 right … π left
                    let next = (low + (1 - t / Double.pi) * span).rounded()
                    if Int(next) != Int(angle) && Int(next) % 15 == 0 { Haptics.play(.selection) }
                    angle = min(max(next, low), high)
                }
                .onEnded { _ in
                    dragging = false
                    commit()
                })
        }
        .environment(\.layoutDirection, .leftToRight)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(lang.s("robot.control.neck"))
        .accessibilityValue(AppLocale.number(Int(angle.rounded())) + "°, " + side(angle))
        .accessibilityAdjustableAction { direction in
            switch direction {
            case .increment: angle = min(angle + 15, high)
            case .decrement: angle = max(angle - 15, low)
            @unknown default: return
            }
            commit()
        }
    }

    private func commit() {
        store.control(api: state.api, device: device, action: "set", value: String(Int(angle.rounded())))
    }
}

/// Her voice as a percent: the number big, a slider under it, sent when the finger lifts.
struct RobotVolume: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DevicesStore
    let device: DeviceItem
    let enabled: Bool

    @State private var level: Double = 0
    @State private var dragging = false

    private var percent: Int {
        let span = Double(max(device.dimmerMax - device.dimmerMin, 1))
        return Int(((level - Double(device.dimmerMin)) / span * 100).rounded())
    }

    var body: some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: percent == 0 ? "speaker.slash.fill" : "speaker.wave.2.fill")
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(width: 28)
                .accessibilityHidden(true)
            Slider(value: $level, in: Double(device.dimmerMin)...Double(max(device.dimmerMax, device.dimmerMin + 1)),
                   step: 1,
                   onEditingChanged: { editing in
                       dragging = editing
                       if !editing {
                           Haptics.play(.selection)
                           store.control(api: state.api, device: device, action: "set", value: String(Int(level)))
                       }
                   })
                .tint(Theme.Colors.accent)
                .accessibilityLabel(lang.s("robot.control.sound"))
                .accessibilityValue(AppLocale.number(percent) + (lang.lang == .ar ? "٪" : "%"))
            Text(AppLocale.number(percent) + (lang.lang == .ar ? "٪" : "%"))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title3)
                .foregroundColor(Theme.Colors.primaryText)
                .monospacedDigit()
                .contentTransition(.numericText())
                .frame(minWidth: 64, alignment: .trailing)
                .accessibilityHidden(true)
        }
        .disabled(!enabled)
        .onAppear { level = Double(Int(device.state) ?? device.dimmerMin) }
        .onChange(of: device.state) { _, new in
            level = DeviceCard.sliderLevel(state: new, min: device.dimmerMin, current: level, dragging: dragging)
        }
    }
}
