import SwiftUI

/// البيت (owner, 14 Dec): only what is really there. The robot first, one row that opens her
/// screen; then his own gear as squares, the last of them adds one; what he timed, and his Sandy
/// boards. With no gear yet, what to do first stands in its place. «+» in the corner adds a device
/// or links a board. Scenes show only with the `scenes` switch (`ScenesAccess`).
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
    @State private var showPairNode = false
    @State private var renamingNode: NodeItem?
    @State private var unpairing: NodeItem?

    /// One part by itself, embedded on another page; nil for the whole page.
    private let only: String?

    init(only: String? = nil) {
        self.only = only
    }

    var body: some View {
        DevicePage(devices: store) { open, edit in whole(open, edit) }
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
            .smallSheet(item: $renamingNode) { node, close in
                RenameCard(heading: lang.s("control.node.renameTitle"),
                           placeholder: lang.s("control.node.labelPlaceholder"),
                           current: node.label, dismiss: close) { label in
                    Task { try? await store.rename(api: state.api, node: node, label: label) }
                }
            }
            .smallSheet(item: $unpairing) { node, close in
                ConfirmCard(title: lang.s("control.node.unpairConfirm"), action: lang.s("control.node.unpair"),
                            dismiss: close) {
                    Task { await store.unpair(api: state.api, node: node) }
                }
            }
    }

    /// What opens a device, and what edits one.
    private typealias Device = (DeviceItem) -> Void

    /// The whole page, or the one part asked for.
    @ViewBuilder
    private func whole(_ open: @escaping Device, _ edit: @escaping Device) -> some View {
        if let only {
            // The stack is there before the part has anything to show: the load hangs on it.
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) { sectionView(only, open, edit) }
        } else {
            screen(open, edit)
        }
    }

    private func screen(_ open: @escaping Device, _ edit: @escaping Device) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                content(open, edit)
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.vertical, Theme.Spacing.md)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("tabs.home"))
        .toolbarTitleDisplayMode(.inlineLarge)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu { ways } label: {
                    Image(systemName: "plus").cornerButton()
                }
                .accessibilityLabel(lang.s("control.add"))
            }
            AccountButton()
        }
        .pullToRefresh { await reload() }
        .animation(Animation.sandy.reduced, value: store.devices.map(\.id))
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
    }

    /// The ways to add something: teach a remote, add a device by hand, link a board.
    @ViewBuilder private var ways: some View {
        if !store.nodes.isEmpty {
            Button { adding = .ir } label: {
                Label(lang.s("control.teach.title"), systemImage: "dot.radiowaves.left.and.right")
            }
            Button { adding = .switch } label: { Label(lang.s("control.device.add"), systemImage: "plus") }
        }
        Button { showPairNode = true } label: {
            Label(lang.s("control.node.pair"), systemImage: "antenna.radiowaves.left.and.right")
        }
    }

    @ViewBuilder
    private func content(_ open: @escaping Device, _ edit: @escaping Device) -> some View {
        if store.loading && store.devices.isEmpty && store.nodes.isEmpty {
            VStack(spacing: Theme.Spacing.md) {
                LoadingDots()
                Text(lang.s("control.loading")).foregroundColor(Theme.Colors.quiet)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, Theme.Spacing.xxl)
        } else {
            // She leads the page, unless he hid her from it.
            if !editor.isEditing, page.page.visible.contains(where: { $0.kind == .section && $0.ref == "robot" }) {
                robotRow
            }
            // In his order and sizes (`PageCanvas`, the page `home`): this page's own parts, and
            // any feature, device, part of another page or page of his he put here.
            PageCanvas(model: page, editor: editor, devices: store, family: "home",
                       part: { sectionView($0, open, edit) }, openDevice: open, editDevice: edit)
        }
    }

    /// The screen's own parts, by the keys the server knows (`screen_layout.SECTIONS["home"]`).
    @ViewBuilder
    private func sectionView(_ key: String, _ open: @escaping Device, _ edit: @escaping Device) -> some View {
        switch key {
        case "devices": roomDevices(open, edit)
        case "timers":
            if !store.timers.isEmpty {
                CardGroup(title: lang.s("control.timers.title")) {
                    DeviceTimersSection(timers: store.timers, devices: store.devices) { timer in
                        Task { await store.cancelTimer(api: state.api, timer) }
                    }
                }
            }
        case "robot": if only != nil || editor.isEditing { robotRow }
        case "scenes":
            if state.showsScenes {
                PageGroup(title: lang.s("robot.scenes")) { ScenesSection(store: scenes, devices: store.devices) }
            }
        case "boards": boards
        default: EmptyView()
        }
    }

    /// His devices by room, but the ones he put on this page by themselves.
    @ViewBuilder
    private func roomDevices(_ open: @escaping Device, _ edit: @escaping Device) -> some View {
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
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                ForEach(rooms, id: \.room) { room in
                    // Rooms are named only when there are two or more.
                    PageGroup(title: rooms.count < 2 ? lang.s("control.devices")
                                : room.room.isEmpty ? lang.s("control.noRoom") : room.room) {
                        DeviceTileRows(devices: room.devices, store: store, open: open, edit: edit)
                    }
                }
                if only == nil { addTile }
            }
        }
    }

    /// The last square: the ways to add one, where the devices are.
    private var addTile: some View {
        Menu { ways } label: {
            Label(lang.s("control.device.add"), systemImage: "plus")
                .font(Theme.Typography.label)
                .foregroundColor(Theme.Colors.ice)
                .frame(maxWidth: .infinity, minHeight: 56)
                .cardSurface()
        }
        .padding(.top, Theme.Spacing.gap - Theme.Spacing.xl)
    }

    /// The empty screen: what a new device is and the one coloured button to teach one.
    private var teachCard: some View {
        VStack(spacing: Theme.Spacing.md) {
            SandyFigure(size: 200, mood: "curious").accessibilityHidden(true)
            StageWords(title: lang.s("control.teach.title"),
                       line: lang.s(store.nodes.isEmpty ? "control.teach.needBoard" : "control.teach.hint"))
            SandyButton(title: lang.s(store.nodes.isEmpty ? "control.node.pair" : "control.teach.start"), wide: false) {
                Haptics.play(.selection)
                if store.nodes.isEmpty { showPairNode = true } else { adding = .ir }
            }
        }
        .frame(maxWidth: .infinity)
    }

    /// The robot in one row, there or not; it opens her screen, with every part of hers.
    @ViewBuilder
    private var robotRow: some View {
        if !store.robotDevices.isEmpty {
            let there = store.robotDevices.contains(where: \.online)
            SandyCard {
                NavigationLink { RobotView() } label: {
                    SandyRow(icon: "face.smiling", title: lang.s("tabs.robot"),
                             value: lang.s(there ? "control.online" : "control.offline"))
                }
                .buttonStyle(.row)
            }
        }
    }

    /// His Sandy boards: their state, and rename, Wi-Fi, the test, «check for updates» and
    /// «update now» (with their switch) and unlinking in a menu.
    @ViewBuilder
    private var boards: some View {
        if !store.nodes.isEmpty {
            CardGroup(title: lang.s("control.section.nodes")) {
                ForEach(store.nodes) { nodeRow($0) }
            }
        }
    }

    private func nodeRow(_ node: NodeItem) -> some View {
        // What its last heartbeat said it runs; a board never heard from says nothing.
        let runs = node.firmwareVersion.isEmpty ? nil
            : String(format: lang.s("control.node.firmware"), node.firmwareVersion)
        return SandyRow(icon: "antenna.radiowaves.left.and.right", title: node.label,
                        detail: [lang.s(node.online ? "control.online" : "control.offline"), runs]
                            .compactMap { $0 }.joined(separator: " · ")) {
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
            } label: { Image(systemName: "ellipsis").bareButton() }
            .accessibilityLabel(lang.s("control.node.more"))
        }
        .accessibilityElement(children: .contain)
    }

    private func reload() async {
        await store.load(api: state.api)
        await store.loadTimers(api: state.api)
    }
}
