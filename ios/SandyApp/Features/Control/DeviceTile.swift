import SwiftUI

struct DeviceTile: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let device: DeviceItem
    @ObservedObject var store: DevicesStore
    let open: () -> Void
    let edit: () -> Void
    /// A remote's two main buttons only, for a copy of the device he set to «الأساسية»
    /// (`LayoutComponent.config["controls"]`); every button otherwise.
    var mainOnly = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack(alignment: .top) {
                Image(systemName: Self.icon(device))
                    .scaledFont(Theme.Icon.lg, weight: .semibold)
                    .foregroundColor(isOn ? Theme.Colors.primaryText : Theme.Colors.secondaryText)
                    .accessibilityHidden(true)
                Spacer(minLength: 0)
            }
            Text(device.label)
                .font(Theme.Typography.headline)
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(2)
                .minimumScaleFactor(0.85)
            Text(device.online ? Self.stateWord(device, lang) : lang.s("control.offline"))
                .font(Theme.Typography.caption)
                .foregroundColor(device.online ? Theme.Colors.secondaryText : Theme.Colors.tertiaryText)
                .lineLimit(1)
                .contentTransition(.opacity)
            Spacer(minLength: 0)
            quickControls
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, minHeight: 150, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(isOn ? Theme.Colors.surface : Theme.Colors.card))
        .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
        .onTapGesture { open() }
        .opacity(device.online ? 1 : 0.6)
        .animation(Animation.easeInOut(duration: 0.2).reduced, value: device.state)
        .accessibilityElement(children: .contain)
        .accessibilityAction(named: lang.s("control.device.open")) { open() }
        .contextMenu {
            Button { edit() } label: { Label(lang.s("control.device.edit"), systemImage: "pencil") }
            // At once, with «تراجع» on the bar (`DevicesStore.delete`).
            Button(role: .destructive) { store.delete(api: state.api, device: device) } label: {
                Label(lang.s("control.device.delete"), systemImage: "trash")
            }
        }
    }

    private var isOn: Bool {
        let s = device.state.lowercased()
        return device.online && !s.isEmpty && s != "off" && s != "0" && s != "close"
    }

    /// The one or two things done most: power for a switch or a light, open and close for a
    /// cover, play and stop for media, the first two remote buttons.
    @ViewBuilder
    private var quickControls: some View {
        switch device.controlType {
        case "switch", "dimmer" where !device.levelsOnly:
            Toggle(isOn: Binding(get: { isOn }, set: { on in
                Haptics.play(.selection)
                store.control(api: state.api, device: device, action: on ? "on" : "off")
            })) {
                Text(device.label).accessibilityHidden(true)
            }
            .labelsHidden()
            .tint(Theme.Colors.accent)
            .accessibilityLabel(device.label)
        case "cover":
            pair(("control.action.open", "open"), ("control.action.close", "close"))
        case "media":
            pair(("control.action.play", "on"), ("control.action.off", "off"))
        case "enum" where device.name != SandyMood.Device.face:
            enumControls
        case "ir":
            let ordered = Self.orderedButtons(device.irButtonNames)
            let buttons = mainOnly ? Array(ordered.prefix(2)) : ordered
            if !buttons.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 84), spacing: Theme.Spacing.xs)],
                          spacing: Theme.Spacing.xs) {
                    ForEach(buttons, id: \.self) { name in
                        chip(name) { store.control(api: state.api, device: device, action: "send", value: name) }
                    }
                }
            }
        default:
            EmptyView()
        }
    }

    private func pair(_ a: (key: String, action: String), _ b: (key: String, action: String)) -> some View {
        HStack(spacing: Theme.Spacing.xs) {
            chip(lang.s(a.key)) { store.control(api: state.api, device: device, action: a.action, value: nil) }
            chip(lang.s(b.key)) { store.control(api: state.api, device: device, action: b.action, value: nil) }
        }
    }

    private func chip(_ title: String, run: @escaping () -> Void) -> some View {
        Button {
            Haptics.play(.selection)
            run()
        } label: {
            Text(title)
                .font(Theme.Typography.caption.weight(.semibold))
                .foregroundColor(Theme.Colors.primaryText)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .padding(.horizontal, Theme.Spacing.sm)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Theme.Colors.background.opacity(0.6)))
        }
        .buttonStyle(PressScale())
        .disabled(!device.online)
    }

    /// Its choices as a menu and its one-shot commands as buttons, every one of them.
    @ViewBuilder
    private var enumControls: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            if !device.choiceValues.isEmpty {
                Menu {
                    ForEach(device.choiceValues, id: \.self) { v in
                        Button(v) { store.control(api: state.api, device: device, action: "set", value: v) }
                    }
                } label: {
                    Label(device.state.isEmpty ? lang.s("control.device.choose") : device.state,
                          systemImage: "chevron.up.chevron.down")
                        .font(Theme.Typography.caption.weight(.semibold))
                        .foregroundColor(Theme.Colors.primaryText)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .background(Capsule().fill(Theme.Colors.background.opacity(0.6)))
                }
                .disabled(!device.online)
            }
            if !device.momentaryValues.isEmpty && !mainOnly {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 84), spacing: Theme.Spacing.xs)],
                          spacing: Theme.Spacing.xs) {
                    ForEach(device.momentaryValues, id: \.self) { v in
                        chip(v) { store.control(api: state.api, device: device, action: "set", value: v) }
                    }
                }
            }
        }
    }

    /// A remote's power buttons first, then the rest by name; all of them (the tile used to
    /// show two, and his fan's other buttons were hidden).
    static func orderedButtons(_ names: [String]) -> [String] {
        let power = ["power", "on", "off", "تشغيل", "طفي", "شغل", "طفّي", "شغّل"]
        let first = names.filter { name in power.contains { name.lowercased().contains($0) } }
        return first + names.filter { !first.contains($0) }
    }

    /// A device whose buttons don't fit two to a square: a remote with more than two, any
    /// device with choices or commands. It takes the whole row.
    static func isWide(_ device: DeviceItem) -> Bool {
        switch device.controlType {
        case "ir": return device.irButtonNames.count > 2
        case "enum": return device.name != SandyMood.Device.face
            && !(device.momentaryValues.isEmpty && device.choiceValues.isEmpty)
        default: return false
        }
    }

    /// A room's devices in rows, in their order: two squares a row, a wide one alone.
    static func rows(_ devices: [DeviceItem]) -> [TileRow] {
        var out: [TileRow] = []
        var waiting: DeviceItem?
        for device in devices {
            if isWide(device) {
                if let w = waiting { out.append(TileRow(devices: [w])) }
                waiting = nil
                out.append(TileRow(devices: [device]))
            } else if let w = waiting {
                out.append(TileRow(devices: [w, device]))
                waiting = nil
            } else {
                waiting = device
            }
        }
        if let w = waiting { out.append(TileRow(devices: [w])) }
        return out
    }

    /// What it is doing, in a word in his language.
    @MainActor
    static func stateWord(_ device: DeviceItem, _ lang: LanguageManager) -> String {
        let s = device.state
        switch device.controlType {
        case "switch":
            return s.isEmpty ? "" : lang.s(s == "on" ? "control.state.on" : "control.state.off")
        case "dimmer":
            return dimmerWord(device, lang)
        case "cover":
            return s.isEmpty ? "" : lang.s(s == "open" ? "control.state.open" : "control.state.closed")
        case "media":
            return mediaWord(s, lang)
        case "enum":
            if device.name == SandyMood.Device.face { return RobotMoods.label("mood", s, lang) }
            return s
        case "ir":
            return device.irButtonNames.isEmpty ? lang.s("control.ir.noButtonsShort")
                : lang.n("control.ir.buttonsCount", device.irButtonNames.count)
        default:
            return ""
        }
    }

    /// A dimmer's level: degrees as they are, anything else as a percent of its range.
    @MainActor
    private static func dimmerWord(_ device: DeviceItem, _ lang: LanguageManager) -> String {
        let s = device.state
        guard let level = Int(s) else { return s == "off" ? lang.s("control.state.off") : "" }
        switch device.dimmerUnit {
        case "deg": return AppLocale.number(level) + "°"
        default:
            let span = max(device.dimmerMax - device.dimmerMin, 1)
            let percent = (level - device.dimmerMin) * 100 / span
            if device.dimmerUnit == nil && level == 0 { return lang.s("control.state.off") }
            return AppLocale.number(percent) + (lang.lang == .ar ? "٪" : "%")
        }
    }

    @MainActor
    private static func mediaWord(_ s: String, _ lang: LanguageManager) -> String {
        switch s {
        case "on": return lang.s("control.state.playing")
        case "pause": return lang.s("control.state.paused")
        case "off": return lang.s("control.state.off")
        default: return ""
        }
    }

    static func icon(_ device: DeviceItem) -> String {
        switch device.controlType {
        case "switch": return "power"
        case "dimmer":
            switch device.dimmerUnit {
            case "deg": return "arrow.left.and.right.circle"
            case "percent": return "speaker.wave.2.fill"
            default: return "lightbulb.fill"
            }
        case "cover": return "blinds.horizontal.closed"
        case "media": return "play.rectangle"
        case "enum": return device.name == SandyMood.Device.face ? "face.smiling" : "slider.horizontal.3"
        case "ir": return "av.remote"
        case "text": return "text.bubble"
        default: return "switch.2"
        }
    }
}

/// Devices as their squares in rows, in their order (`DeviceTile.rows`): on Home control, and on
/// «اليوم» when he put a device there.
struct DeviceTileRows: View {
    let devices: [DeviceItem]
    @ObservedObject var store: DevicesStore
    let open: (DeviceItem) -> Void
    let edit: (DeviceItem) -> Void

    var body: some View {
        // Two squares a row, but a device with more buttons than a square holds takes the row,
        // so every button shows (`DeviceTile.isWide`).
        VStack(spacing: 12) {
            ForEach(DeviceTile.rows(devices)) { row in
                HStack(alignment: .top, spacing: 12) {
                    ForEach(row.devices) { device in
                        DeviceTile(device: device, store: store, open: { open(device) }, edit: { edit(device) })
                    }
                    if row.devices.count == 1, let only = row.devices.first, !DeviceTile.isWide(only) {
                        Color.clear.frame(maxWidth: .infinity)
                    }
                }
            }
        }
    }
}

/// One row of the Home screen's squares: two devices, or one that takes the row.
struct TileRow: Identifiable {
    let devices: [DeviceItem]
    var id: String { devices.map(\.id).joined(separator: "|") }
}

/// Every control one device has (all its remote buttons, teaching a new one), and editing,
/// renaming or deleting it. Read from the store by name, so a refresh shows here at once.
struct DeviceDetailSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let name: String
    @ObservedObject var store: DevicesStore
    let edit: (DeviceItem) -> Void

    private var device: DeviceItem? { store.devices.first { $0.name == name } }

    var body: some View {
        SandySheet(title: device?.label ?? "") {
            if let device {
                Text(device.online ? DeviceTile.stateWord(device, lang) : lang.s("control.offline"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
                DeviceCard(device: device, store: store, chrome: false)
                HStack(spacing: Theme.Spacing.sm) {
                    action(lang.s("control.device.edit"), "pencil") {
                        dismiss()
                        Task { @MainActor in
                            try? await Task.sleep(for: .milliseconds(350))
                            edit(device)
                        }
                    }
                    action(lang.s("control.device.delete"), "trash", tint: Theme.Colors.danger) {
                        store.delete(api: state.api, device: device)
                        dismiss()
                    }
                }
            }
        }
    }

    private func action(_ title: String, _ icon: String, tint: Color = Theme.Colors.primaryText,
                        run: @escaping () -> Void) -> some View {
        Button(action: run) {
            Label(title, systemImage: icon)
                .font(Theme.Typography.button)
                .foregroundColor(tint)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background(Capsule().fill(Theme.Colors.surface))
        }
        .buttonStyle(PressScale())
    }
}
