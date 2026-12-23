import SwiftUI

/// Home control (owner, 14 Dec): only what is really there. His own gear first, as tiles with
/// their state in a word and every control they have; the robot's parts as rows that open
/// the robot screen; his Sandy boards under them. With no gear yet, «علّمني جهاز جديد» is the
/// screen and its button the one coloured thing on it. «+» in the toolbar adds a device or links
/// a board. Scenes show only with the `scenes` switch (`ScenesAccess`).
///
/// Since 20 Dec 2026 it is the built-in page `home` (`UI_CUSTOMIZATION.md`): those parts and
/// whatever else he puts here, in his order and sizes (`PageCanvas`), and the host of its parts on
/// any other page (`ControlView(only:)`, `ForeignPart`).
struct ControlView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    /// Room scenes live here, with the devices they switch (hidden behind the switch).
    @StateObject private var scenes = RobotStore()
    @StateObject private var store = DevicesStore()
    @ObservedObject private var page = LayoutStore.shared.model("home")
    @StateObject private var editor = PageEditor(pageID: "home")

    @State private var adding: ControlType?
    @State private var editingDevice: DeviceItem?
    @State private var openDevice: DeviceItem?
    @State private var showPairNode = false
    @State private var renamingNode: NodeItem?
    @State private var unpairing: NodeItem?
    /// His timed device commands («طفّي المكيف بعد ساعة»), read with the devices.
    @State private var timers: [DeviceTimer] = []

    /// One part by itself, embedded on another page; nil for the whole page.
    private let only: String?

    init(only: String? = nil) {
        self.only = only
    }

    var body: some View {
        whole
            .sheet(item: $editingDevice) { device in
                DeviceSheet(nodes: store.nodes, existing: device) { draft in
                    try await store.update(api: state.api, device: device, draft: draft)
                }
                .environmentObject(state)
                .environmentObject(lang)
            }
            .sheet(item: $openDevice) { device in
                DeviceDetailSheet(name: device.name, store: store,
                                  edit: { editingDevice = $0 })
                    .environmentObject(state)
                    .environmentObject(lang)
            }
            .task { await reload() }
            .refreshOnReturn { await reload() }
            // After a chat turn or a call: «طفي الضو» shows on the tile too.
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await reload() }
            }
            .sheet(item: $adding) { type in
                DeviceSheet(nodes: store.nodes, startType: type) { draft in
                    try await store.add(api: state.api, draft: draft)
                }
                .environmentObject(state)
                .environmentObject(lang)
            }
            .sheet(isPresented: $showPairNode) {
                NodePairSheet(
                    onPair: { code, label in
                        try await store.pair(api: state.api, code: code, label: label)
                    },
                    onConfirm: { code, presence, label in
                        try await store.confirmPair(api: state.api, code: code,
                                                    presence: presence, label: label)
                    })
                .environmentObject(lang)
            }
            .bubble(item: $renamingNode) { node, close in
                RenameCard(heading: lang.s("control.node.renameTitle"), placeholder: lang.s("control.node.labelPlaceholder"),
                           current: node.label, dismiss: close) { label in
                    Task { try? await store.rename(api: state.api, node: node, label: label) }
                }
            }
            .bubble(item: $unpairing) { node, close in
                ConfirmCard(title: lang.s("control.node.unpairConfirm"), action: lang.s("control.node.unpair"),
                            dismiss: close) {
                    Task { await store.unpair(api: state.api, node: node) }
                }
            }
    }

    /// The whole page, or the one part asked for.
    @ViewBuilder
    private var whole: some View {
        if let only {
            // The stack is there before the part has anything to show: the load hangs on it.
            VStack(alignment: .leading, spacing: Theme.Spacing.section) { sectionView(only) }
        } else {
            screen
        }
    }

    private var screen: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.section) {
                if store.demo { DemoBanner() }
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                content
            }
            .padding(Theme.Spacing.md)
            .padding(.bottom, Theme.Spacing.xxl)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("control.title"))
        .toolbar {
            if !store.demo {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        if !store.nodes.isEmpty {
                            Button { adding = .ir } label: {
                                Label(lang.s("control.teach.title"), systemImage: "dot.radiowaves.left.and.right")
                            }
                            Button { adding = .switch } label: {
                                Label(lang.s("control.device.add"), systemImage: "plus")
                            }
                        }
                        Button { showPairNode = true } label: {
                            Label(lang.s("control.node.pair"), systemImage: "antenna.radiowaves.left.and.right")
                        }
                    } label: {
                        Image(systemName: "plus")
                            .scaledFont(Theme.Icon.md, weight: .semibold)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .accessibilityLabel(lang.s("control.add"))
                }
            }
        }
        .pullToRefresh {
            await store.load(api: state.api)
            await loadTimers()
        }
        .animation(Animation.spring(response: 0.45, dampingFraction: 0.82).reduced, value: store.devices.map(\.id))
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
    }

    @ViewBuilder
    private var content: some View {
        if store.loading && store.devices.isEmpty && store.nodes.isEmpty {
            HStack(spacing: Theme.Spacing.sm) {
                LoadingDots()
                Text(lang.s("control.loading"))
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, Theme.Spacing.xxl)
        } else {
            // In his order and sizes (`PageCanvas`, the page `home`): this page's own parts, and
            // any feature, device, part of another page or page of his he put here.
            PageCanvas(model: page, editor: editor, devices: store, family: "home",
                       part: { sectionView($0) },
                       openDevice: { openDevice = $0 }, editDevice: { editingDevice = $0 })
        }
    }

    /// The screen's own parts, by the keys the server knows (`screen_layout.SECTIONS["home"]`).
    @ViewBuilder
    private func sectionView(_ key: String) -> some View {
        switch key {
        case "devices": roomDevices
        case "timers":
            if !timers.isEmpty {
                group(lang.s("control.timers.title")) {
                    DeviceTimersSection(timers: timers, devices: store.devices) { timer in
                        Task { await cancelTimer(timer) }
                    }
                }
            }
        case "robot": robotRows
        case "scenes":
            if state.showsScenes {
                group(lang.s("robot.scenes")) { ScenesSection(store: scenes, devices: store.devices) }
            }
        case "boards": boards
        default: EmptyView()
        }
    }

    /// His devices by room, but the ones he put on this page by themselves.
    @ViewBuilder
    private var roomDevices: some View {
        if store.homeDevices.isEmpty {
            teachCard
        } else {
            let placed = Set(page.page.visible.filter { $0.kind == .device }.map(\.ref))
            let rooms = store.roomGroups
                .map { byRoom in
                    DevicesStore.RoomGroup(room: byRoom.room,
                                           devices: byRoom.devices.filter { !placed.contains($0.name) })
                }
                .filter { !$0.devices.isEmpty }
            ForEach(rooms, id: \.room) { room in
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    // Rooms are named only when there are two or more.
                    if rooms.count > 1 {
                        Text(room.room.isEmpty ? lang.s("control.noRoom") : room.room)
                            .scaledFont(13, weight: .semibold, design: .rounded)
                            .foregroundColor(Theme.Colors.tertiaryText)
                            .accessibilityAddTraits(.isHeader)
                            .padding(.horizontal, Theme.Spacing.xs)
                    }
                    DeviceTileRows(devices: room.devices, store: store,
                                   open: { openDevice = $0 }, edit: { editingDevice = $0 })
                }
            }
        }
    }

    /// The empty screen: what a new device is and the one coloured button to teach one.
    private var teachCard: some View {
        VStack(spacing: Theme.Spacing.md) {
            SandyAvatar(size: 64, mood: .happy)
            Text(lang.s("control.teach.title"))
                .scaledFont(22, weight: .bold, design: .rounded, relativeTo: .title2)
                .foregroundColor(Theme.Colors.primaryText)
                .multilineTextAlignment(.center)
            Text(lang.s(store.nodes.isEmpty ? "control.teach.needBoard" : "control.teach.hint"))
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if !store.demo {
                Button {
                    Haptics.play(.selection)
                    if store.nodes.isEmpty { showPairNode = true } else { adding = .ir }
                } label: {
                    Text(lang.s(store.nodes.isEmpty ? "control.node.pair" : "control.teach.start"))
                        .font(Theme.Typography.button)
                        .foregroundColor(Theme.Colors.onAccent)
                        .padding(.horizontal, Theme.Spacing.xl)
                        .frame(minHeight: 48)
                        .background(Capsule().fill(Theme.Colors.accent))
                }
                .buttonStyle(PressScale())
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.xl)
        .padding(.horizontal, Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Colors.card))
    }

    /// Her parts, one row each with what they show now; a row opens the robot screen.
    @ViewBuilder
    private var robotRows: some View {
        let order = [SandyMood.Device.face, RobotPart.head, RobotPart.screen, RobotPart.volume]
        let parts = order.compactMap { name in store.robotDevices.first { $0.name == name } }
        if !parts.isEmpty {
            group(lang.s("tabs.robot")) {
                VStack(spacing: 0) {
                    ForEach(Array(parts.enumerated()), id: \.element.id) { index, part in
                        if index > 0 { divider }
                        NavigationLink { RobotView() } label: {
                            RobotRow(icon: DeviceTile.icon(part), title: part.label, value: DeviceTile.stateWord(part, lang))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    /// His Sandy boards: their state, and rename, Wi-Fi, the test, «check for updates» and
    /// «update now» (with their switch) and unlinking in a menu.
    @ViewBuilder
    private var boards: some View {
        if !store.nodes.isEmpty {
            group(lang.s("control.section.nodes")) {
                VStack(spacing: 0) {
                    ForEach(Array(store.nodes.enumerated()), id: \.element.id) { index, node in
                        if index > 0 { divider }
                        nodeRow(node)
                    }
                }
            }
        }
    }

    private func nodeRow(_ node: NodeItem) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: "antenna.radiowaves.left.and.right")
                .scaledFont(Theme.Icon.md, weight: .semibold)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(node.label)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Text(lang.s(node.online ? "control.online" : "control.offline"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(node.online ? Theme.Colors.success : Theme.Colors.tertiaryText)
                // What its last heartbeat said it runs; a board never heard from says nothing.
                if !node.firmwareVersion.isEmpty {
                    Text(String(format: lang.s("control.node.firmware"), node.firmwareVersion))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
            }
            Spacer(minLength: 0)
            if !store.demo {
                Menu {
                    Button { renamingNode = node } label: {
                        Label(lang.s("control.node.rename"), systemImage: "pencil")
                    }
                    NavigationLink {
                        NodeWiFiView(node: node, onFinished: {
                            await store.load(api: state.api)
                            return store.nodes.first { $0.id == node.id }
                        })
                    } label: { Label(lang.s("wifi.title"), systemImage: "wifi") }
                    NavigationLink { RobotTestView(store: store, node: node) } label: {
                        Label(lang.s("robot.test.title"), systemImage: "waveform.badge.magnifyingglass")
                    }
                    if RobotUpdateAccess.shows(on: state.serverFeatures.on) {
                        Button {
                            Task { await store.checkForUpdate(api: state.api, node: node) }
                        } label: {
                            Label(lang.s("control.node.update.check"),
                                  systemImage: "arrow.triangle.2.circlepath")
                        }
                        .disabled(store.checkingUpdate != nil)
                        Button {
                            Task { await store.checkForUpdate(api: state.api, node: node, force: true) }
                        } label: {
                            Label(lang.s("control.node.update.now"),
                                  systemImage: "arrow.down.circle")
                        }
                        .disabled(store.checkingUpdate != nil)
                    }
                    Button(role: .destructive) { unpairing = node } label: {
                        Label(lang.s("control.node.unpair"), systemImage: "minus.circle")
                    }
                } label: {
                    Image(systemName: "ellipsis")
                        .scaledFont(Theme.Icon.md, weight: .semibold)
                        .foregroundColor(Theme.Colors.secondaryText)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(lang.s("control.node.more"))
            }
        }
        .frame(minHeight: 52)
        .accessibilityElement(children: .contain)
    }

    private func reload() async {
        await store.load(api: state.api)
        await loadTimers()
    }

    private func loadTimers() async {
        guard !store.demo, let rows = try? await state.api.schedules(kind: "scene") else { return }
        timers = DeviceTimer.make(rows)
    }

    /// Gone from the list once the server (or the phone's outbox) has it, as a reminder's cancel.
    private func cancelTimer(_ timer: DeviceTimer) async {
        do {
            try await state.api.deleteSchedule(id: timer.id)
            Haptics.play(.selection)
            timers.removeAll { $0.id == timer.id }
        } catch {
            store.notify("control.timers.cancelFailed")
        }
    }

    private var divider: some View {
        Rectangle().fill(Theme.Colors.hairline).frame(height: 1).padding(.leading, 44)
    }

    private func group<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(title)
                .scaledFont(13, weight: .semibold, design: .rounded)
                .foregroundColor(Theme.Colors.tertiaryText)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, Theme.Spacing.xs)
            content()
                .padding(.horizontal, Theme.Spacing.md)
                .padding(.vertical, Theme.Spacing.xs)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.Colors.card))
        }
    }
}

/// One of his devices as a square: its icon, name and state in a word, and its main one or two
/// controls. A tap opens every control it has; a long press edits or deletes it.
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
            if !store.demo {
                Button { edit() } label: { Label(lang.s("control.device.edit"), systemImage: "pencil") }
                // At once, with «تراجع» on the bar (`DevicesStore.delete`).
                Button(role: .destructive) { store.delete(api: state.api, device: device) } label: {
                    Label(lang.s("control.device.delete"), systemImage: "trash")
                }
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
            .disabled(store.demo)
        case "cover":
            pair(("control.action.open", "open", nil), ("control.action.close", "close", nil))
        case "media":
            pair(("control.action.play", "on", nil), ("control.action.off", "off", nil))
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

    private func pair(_ a: (key: String, action: String, value: String?),
                      _ b: (key: String, action: String, value: String?)) -> some View {
        HStack(spacing: Theme.Spacing.xs) {
            chip(lang.s(a.key)) { store.control(api: state.api, device: device, action: a.action, value: a.value) }
            chip(lang.s(b.key)) { store.control(api: state.api, device: device, action: b.action, value: b.value) }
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
        .disabled(store.demo || !device.online)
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
                .disabled(store.demo || !device.online)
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
            guard let level = Int(s) else { return s == "off" ? lang.s("control.state.off") : "" }
            switch device.dimmerUnit {
            case "deg": return AppLocale.number(level) + "°"
            default:
                let span = max(device.dimmerMax - device.dimmerMin, 1)
                let percent = (level - device.dimmerMin) * 100 / span
                if device.dimmerUnit == nil && level == 0 { return lang.s("control.state.off") }
                return AppLocale.number(percent) + (lang.lang == .ar ? "٪" : "%")
            }
        case "cover":
            return s.isEmpty ? "" : lang.s(s == "open" ? "control.state.open" : "control.state.closed")
        case "media":
            switch s {
            case "on": return lang.s("control.state.playing")
            case "pause": return lang.s("control.state.paused")
            case "off": return lang.s("control.state.off")
            default: return ""
            }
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
                if !store.demo {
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
