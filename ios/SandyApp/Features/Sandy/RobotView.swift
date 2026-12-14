import SwiftUI

/// The robot screen (owner, 14 Dec): one status line on top, then her face, her neck and her
/// voice, and a short list of the rest (the parts test, her Wi-Fi, her knowing his voice, why a
/// part is missing, her key, linking). While she is off every control is dimmed and does
/// nothing, so no tap looks like it worked. The mics, the speaker sweep and the other parts are
/// on the parts test. Scenes are not here: they belong to home control.
struct RobotView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    /// Her state now (the live pulse) and her face.
    @StateObject private var store = RobotStore()
    /// Her parts are devices: the neck, the screen and the voice, the test and the Wi-Fi read them.
    @StateObject private var devices = DevicesStore()

    @Environment(\.scenePhase) private var scenePhase
    /// The screen is really shown: the app coming back does not start the pulse for a hidden tab.
    @State private var visible = false

    /// The board that speaks: the robot.
    private var robotNode: NodeItem? {
        devices.nodes.first { $0.capabilities.contains("audio") }
    }

    /// Controls work only while she is on (and before the first pulse, which is quick).
    private var enabled: Bool { store.live?.online ?? !store.liveLoaded }

    private func part(_ name: String) -> DeviceItem? {
        devices.robotDevices.first { $0.name == name }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.section) {
                if store.demo { DemoBanner() }
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .info)
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                if let node = store.live {
                    VStack(spacing: Theme.Spacing.sm) {
                        RobotStatusLine(node: node)
                        RobotFaultLines(node: node)
                    }
                    controls
                } else if store.liveLoaded && !store.demo {
                    noRobot
                } else if !store.liveLoaded {
                    LoadingDots()
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, Theme.Spacing.xl)
                }
                links
                if let version = store.live?.firmwareVersion, !version.isEmpty {
                    Text(String(format: lang.s("robot.version"), version))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.tertiaryText)
                        .frame(maxWidth: .infinity)
                }
            }
            .padding(Theme.Spacing.md)
            .padding(.bottom, Theme.Spacing.xxl)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("tabs.robot"))
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: enabled)
        .task { await devices.load(api: state.api) }
        .pullToRefresh {
            await store.refreshLive(api: state.api)
            await devices.load(api: state.api)
        }
        // A pulse every five seconds while the screen is shown; it stops when it goes or the
        // app goes to the back, and comes back with it.
        .onAppear { visible = true; store.startLive(api: state.api) }
        .onDisappear { visible = false; store.stopLive() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && visible { store.startLive(api: state.api) } else { store.stopLive() }
        }
    }

    /// Her face, her neck, her voice: one card each, dimmed and closed while she is off.
    private var controls: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            if store.has(SandyMood.Device.face) || part(RobotPart.screen) != nil {
                section("robot.control.face") {
                    if store.has(SandyMood.Device.face) { RobotMoods(store: store, enabled: enabled) }
                    if let screen = part(RobotPart.screen) {
                        RobotScreenControls(store: devices, device: screen, enabled: enabled)
                    }
                }
            }
            if let head = part(RobotPart.head) {
                section("robot.control.neck") { NeckDial(store: devices, device: head, enabled: enabled) }
            }
            if let volume = part(RobotPart.volume) {
                section("robot.control.sound") { RobotVolume(store: devices, device: volume, enabled: enabled) }
            }
        }
        .opacity(enabled ? 1 : 0.4)
        .allowsHitTesting(enabled)
        .accessibilityHint(enabled ? "" : lang.s("robot.status.offline"))
    }

    private func section<Content: View>(_ titleKey: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            Text(lang.s(titleKey))
                .scaledFont(13, weight: .semibold, design: .rounded)
                .foregroundColor(Theme.Colors.tertiaryText)
                .accessibilityAddTraits(.isHeader)
            content()
        }
        .sandyCard()
    }

    private var noRobot: some View {
        VStack(spacing: Theme.Spacing.md) {
            SandyRobot(size: 56, animated: false, mood: "sleepy")
                .accessibilityHidden(true)
            Text(lang.s("robot.live.noRobot"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.lg)
    }

    /// Everything else about her, one row each, no explaining under them.
    private var links: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let node = robotNode {
                link("waveform.badge.magnifyingglass", "robot.test.title") {
                    RobotTestView(store: devices, node: node)
                }
                divider
                link("wifi", "wifi.title", value: store.live?.ssid ?? "") {
                    NodeWiFiView(node: node, onFinished: {
                        await devices.load(api: state.api)
                        return devices.nodes.first { $0.id == node.id }
                    })
                }
                divider
            }
            link("person.wave.2", "robot.hub.voice") { VoiceLearnView() }
            divider
            link("stethoscope", "robot.hub.diagnose") { DiagnoseView() }
            if let node = store.live, !store.demo {
                divider
                RobotRekeyRow(store: store, node: node)
            }
            divider
            link("link", "robot.hub.pairing") { AccountView() }
        }
        .padding(.horizontal, Theme.Spacing.md)
        .padding(.vertical, Theme.Spacing.xs)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Colors.card))
    }

    private var divider: some View {
        Rectangle().fill(Theme.Colors.hairline).frame(height: 1).padding(.leading, 44)
    }

    private func link<Destination: View>(_ icon: String, _ titleKey: String, value: String = "",
                                         @ViewBuilder destination: @escaping () -> Destination) -> some View {
        NavigationLink(destination: destination) {
            RobotRow(icon: icon, title: lang.s(titleKey), value: value)
        }
        .buttonStyle(.plain)
    }
}

/// Scenes show only for an account with `scenes` in `/api/features`' `on`. Off by default:
/// the devices the old scenes switched left with the room board on 14 Oct, so a scene's
/// «play» did nothing real. The code and the data stay for when real devices come back.
enum ScenesAccess {
    static let flag = "scenes"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// المشاهد — بالتحكّم بالبيت: تشغيلها، وإضافتها، وتعديلها، وحذفها. نفس `RobotStore`
/// اللي بيقرأ منه الفوكس مشاهد البداية والنهاية.
struct ScenesSection: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    /// The devices a scene can switch: the same rows as home control.
    let devices: [DeviceItem]
    @State private var editing: DeviceScene?
    @State private var showAdd = false

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            if store.scenes.isEmpty && !store.loading {
                Text(lang.s("robot.empty"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            ForEach(store.scenes) { scene in sceneCard(scene) }
            if !store.demo {
                SandyButton(title: lang.s("robot.add"),
                            systemImage: "plus.circle.fill", style: .secondary, fillWidth: true) {
                    showAdd = true
                }
            }
        }
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.8).reduced, value: store.scenes.map(\.id))
        .task { await store.load(api: state.api) }
        .sheet(item: $editing) { sc in
            SceneEditorSheet(store: store, scene: sc, devices: devices)
                .environmentObject(state).environmentObject(lang)
        }
        .sheet(isPresented: $showAdd) {
            SceneEditorSheet(store: store, scene: nil, devices: devices)
                .environmentObject(state).environmentObject(lang)
        }
    }

    private func sceneCard(_ scene: DeviceScene) -> some View {
        SandyCard {
            HStack(spacing: Theme.Spacing.md) {
                Text(scene.icon).font(.title2)
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(scene.label)
                        .font(Theme.Typography.headline)
                        .foregroundColor(Theme.Colors.primaryText)
                    Text(actionsSummary(scene.actions))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
                Button {
                    Task { await store.apply(api: state.api, scene: scene) }
                } label: {
                    HStack(spacing: Theme.Spacing.xs) {
                        if store.applying == scene.name {
                            LoadingDots(color: Theme.Colors.onAccent)
                        } else {
                            Image(systemName: "play.fill")
                                .scaledFont(Theme.Icon.sm, weight: .semibold)
                        }
                        Text(lang.s("robot.apply"))
                    }
                    .font(Theme.Typography.button)
                    .foregroundColor(Theme.Colors.onAccent)
                    .padding(.vertical, Theme.Spacing.sm).padding(.horizontal, Theme.Spacing.md)
                    .background(Capsule().fill(
                        LinearGradient(colors: [Theme.Colors.accent, Theme.Colors.accentDeep],
                                       startPoint: .topLeading, endPoint: .bottomTrailing)))
                }
                .buttonStyle(.plain)
                .disabled(store.demo)
            }
        }
        .contextMenu {
            if !store.demo {
                Button { editing = scene } label: {
                    Label(lang.s("robot.edit"), systemImage: "slider.horizontal.3")
                }
                Button(role: .destructive) {
                    Task { await store.remove(api: state.api, scene: scene) }
                } label: {
                    Label(lang.s("robot.delete"), systemImage: "trash")
                }
            }
        }
    }

    private func actionsSummary(_ actions: [SceneAction]) -> String {
        actions.map { a in
            "\(devices.first { $0.name == a.device }?.label ?? a.device) \(a.value)"
        }.joined(separator: " · ")
    }
}

// MARK: - محرّر مشهد (إضافة/تعديل الأجهزة)

private struct SceneEditorSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    let store: RobotStore
    /// nil = إضافة مشهد جديد، غير nil = تعديل أفعال مشهد قائم.
    let scene: DeviceScene?
    /// His devices, what an action can name.
    let devices: [DeviceItem]

    @State private var name = ""
    @State private var label = ""
    @State private var icon = "🎛️"
    @State private var actions: [SceneAction] = []
    @State private var busy = false
    @State private var err = ""

    private var isEditing: Bool { scene != nil }

    var body: some View {
        NavigationStack {
            ZStack {
                SandyBackground()
                ScrollView {
                    VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                        if !err.isEmpty { SandyNotice(err, kind: .gentleWarning) }

                        if !isEditing {
                            field(lang.s("robot.labelPlaceholder"), $label)
                            field(lang.s("robot.namePlaceholder"), $name)
                        }

                        ForEach($actions) { $act in
                            actionRow($act)
                        }

                        if devices.isEmpty {
                            SandyNotice(lang.s("robot.noDevices"), kind: .gentleWarning)
                        } else {
                            SandyButton(title: lang.s("robot.addAction"),
                                        systemImage: "plus", style: .secondary) {
                                actions.append(Self.firstAction(devices[0]))
                            }
                        }

                        SandyButton(title: lang.s("robot.save"),
                                    systemImage: "checkmark", isLoading: busy, fillWidth: true) {
                            Task { await save() }
                        }
                    }
                    .padding(Theme.Spacing.md)
                }
            }
            .navigationTitle(scene?.label ?? lang.s("robot.add"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("robot.cancel")) { dismiss() }
                }
            }
        }
        .onAppear {
            if let scene {
                label = scene.label; name = scene.name; icon = scene.icon
                actions = scene.actions
            } else if let first = devices.first {
                actions = [Self.firstAction(first)]
            }
        }
    }

    private func field(_ placeholder: String, _ value: Binding<String>) -> some View {
        TextField(placeholder, text: value)
            .padding(Theme.Spacing.sm)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.control).fill(.ultraThinMaterial))
    }

    /// A new action on this device, with a value it takes.
    static func firstAction(_ device: DeviceItem) -> SceneAction {
        SceneAction(device: device.name, value: options(for: device)?.first ?? String(device.dimmerMax))
    }

    /// The values a device takes, as a list; nil for a level or free text (a field).
    static func options(for device: DeviceItem) -> [String]? {
        switch device.controlType {
        case "switch": return ["on", "off"]
        case "media":  return ["on", "off", "pause"]
        case "cover":  return ["open", "close", "stop"]
        case "enum":   return device.enumValues
        case "ir":     return device.irButtonNames
        default:       return nil
        }
    }

    private func actionRow(_ act: Binding<SceneAction>) -> some View {
        let device = devices.first { $0.name == act.wrappedValue.device }
        return HStack(spacing: Theme.Spacing.sm) {
            Picker("", selection: act.device) {
                ForEach(devices) { d in Text(d.label).tag(d.name) }
                // A room word saved before devices were rows, that no device of his answers to.
                if device == nil {
                    Text("\(act.wrappedValue.device) — \(lang.s("robot.notADevice"))")
                        .tag(act.wrappedValue.device)
                }
            }
            .pickerStyle(.menu)
            .tint(Theme.Colors.accent)
            .onChange(of: act.wrappedValue.device) { _, name in
                if let d = devices.first(where: { $0.name == name }) {
                    act.wrappedValue.value = Self.firstAction(d).value
                }
            }

            // قيمة: قائمة جاهزة لو الجهاز له خيارات، وإلا حقل حر.
            if let device, let opts = Self.options(for: device), !opts.isEmpty {
                Picker("", selection: act.value) {
                    ForEach(opts, id: \.self) { Text($0).tag($0) }
                }
                .pickerStyle(.menu)
                .tint(Theme.Colors.accent)
            } else {
                TextField("0", text: act.value)
                    .keyboardType(.default)
                    .multilineTextAlignment(.center)
                    .padding(Theme.Spacing.sm)
                    .background(RoundedRectangle(cornerRadius: Theme.Radius.control).fill(.ultraThinMaterial))
            }
            Spacer(minLength: 0)
            Button {
                actions.removeAll { $0.id == act.wrappedValue.id }
            } label: {
                Image(systemName: "minus.circle.fill").foregroundColor(Theme.Colors.danger)
                    .accessibilityLabel(LanguageManager.shared.s("a11y.removeAction"))
            }
            .buttonStyle(.plain)
        }
    }

    private func save() async {
        busy = true; err = ""
        let clean = actions.filter {
            !$0.device.isEmpty && !$0.value.trimmingCharacters(in: .whitespaces).isEmpty
        }
        let ok: Bool
        if let scene {
            ok = await store.update(api: state.api, scene: scene, actions: clean)
        } else {
            let slug = name.trimmingCharacters(in: .whitespaces)
                .lowercased().replacingOccurrences(of: " ", with: "_")
            guard !slug.isEmpty else { busy = false; return }
            ok = await store.add(api: state.api, name: slug,
                                 label: label.isEmpty ? slug : label,
                                 icon: icon, actions: clean)
        }
        busy = false
        if ok { dismiss() } else { err = store.notice }
    }
}
