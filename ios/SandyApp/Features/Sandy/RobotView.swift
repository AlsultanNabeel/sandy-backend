import SwiftUI

/// The robot: her in her home as its screen shows her, the mood she is in, how she is connected,
/// and her face, her voice, her neck and her Wi-Fi as rows. Looking after her (his voice, the test,
/// what happened, her key, linking) is a page behind the corner. Off, the screen says since when and
/// what to do, so no control looks like it worked. Scenes are not here: they belong to home control.
struct RobotView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    /// Her state now (the live pulse) and her face.
    @StateObject private var store = RobotStore()
    /// Her parts are devices: the neck, the screen and the voice, the test and the Wi-Fi read them.
    @StateObject private var devices = DevicesStore()

    /// Controls work only while she is on (and before the first pulse, which is quick).
    private var enabled: Bool { store.live?.online ?? !store.liveLoaded }

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.xl) {
                if let node = store.live, enabled {
                    screen(node)
                } else if store.liveLoaded {
                    away
                } else {
                    LoadingDots().frame(maxWidth: .infinity).padding(.vertical, Theme.Spacing.xxl)
                }
            }
            .padding(.bottom, Theme.Spacing.xl)
        }
        .background(SandyBackground())
        .navigationTitle("")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                NavigationLink { RobotCarePage(store: store, devices: devices) } label: {
                    Image(systemName: "ellipsis").cornerButton()
                }
                .accessibilityLabel(lang.s("robot.care"))
            }
        }
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.notice)
        .animation(Animation.easeInOut(duration: 0.25).reduced, value: enabled)
        .task { await devices.load(api: state.api) }
        .pullToRefresh {
            await store.refreshLive(api: state.api)
            await devices.load(api: state.api)
        }
        .followsRobot(store)
    }

    /// She is on: her home as she stands in it, in words, and what of her he can change.
    private func screen(_ node: RobotLiveNode) -> some View {
        VStack(spacing: Theme.Spacing.xl) {
            SandyFigure(size: 220, look: .home, mood: store.displayMood)
                .clipShape(RoundedRectangle(cornerRadius: 56, style: .continuous))
                .shadow(color: Theme.Colors.body.opacity(0.45), radius: 28)
                .padding(.top, Theme.Spacing.lg)
                .accessibilityHidden(true)
            StageWords(caption: lang.s("tabs.robot"), title: RobotMoods.label("mood", store.displayMood, lang),
                       line: RobotStatus.line(node, lang: lang))
            RobotNotices(store: store, node: node)
            VStack(spacing: Theme.Spacing.sm) {
                if store.face != nil || devices.part(RobotPart.screen) != nil {
                    row("face.smiling", "robot.control.face",
                        value: RobotMoods.label("mood", store.displayMood, lang)) {
                        RobotFacePage(store: store, devices: devices)
                    }
                }
                if let volume = devices.part(RobotPart.volume) {
                    row("speaker.wave.2", "robot.control.sound",
                        value: RobotVolume.percent(of: volume, at: Int(volume.state) ?? volume.dimmerMin)) {
                        RobotBodyPage(store: store, devices: devices)
                    }
                }
                if let head = devices.part(RobotPart.head) {
                    row("arrow.left.and.right", "robot.control.neck", value: NeckDial.degrees(head)) {
                        RobotBodyPage(store: store, devices: devices)
                    }
                }
                if let board = devices.robotNode {
                    row("wifi", "wifi.title", value: store.live?.ssid ?? "") { devices.wifiPage(board, state.api) }
                }
            }
        }
        .padding(.horizontal, Theme.Spacing.lg)
    }

    /// She is off, or there is no robot yet.
    private var away: some View {
        VStack(spacing: Theme.Spacing.lg) {
            SandyScene(mood: "sleepy")
            Group {
                if let node = store.live {
                    StageWords(caption: lang.s("tabs.robot"), title: RobotStatus.line(node, lang: lang))
                    NavigationLink(lang.s("robot.status.whatToDo")) { DiagnoseView() }
                        .buttonStyle(.sandySecond)
                } else {
                    StageWords(title: lang.s("tabs.robot"), line: lang.s("robot.live.noRobot"))
                    NavigationLink(lang.s("robot.hub.pairing")) { AccountView() }
                        .buttonStyle(.sandyMain)
                }
            }
            .padding(.horizontal, Theme.Spacing.lg)
        }
    }

    private func row<Page: View>(_ icon: String, _ titleKey: String, value: String,
                                 @ViewBuilder page: @escaping () -> Page) -> some View {
        NavigationLink(destination: page) { SandyRow(icon: icon, title: lang.s(titleKey), value: value) }
            .buttonStyle(.plain)
    }
}

/// Everything else about her, one row each: what she knows of him, and looking after her.
struct RobotCarePage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    @ObservedObject var devices: DevicesStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                if !store.notice.isEmpty { SandyNotice(store.notice) }
                link("mic", "robot.hub.voice") { VoiceLearnView() }
                if let board = devices.robotNode {
                    link("waveform.path.ecg", "robot.test.title") { RobotTestView(store: devices, node: board) }
                    link("wifi", "wifi.title") { devices.wifiPage(board, state.api) }
                }
                link("book", "robot.hub.events") { RobotEventsView() }
                link("info.circle", "robot.hub.diagnose") { DiagnoseView() }
                Spacer().frame(height: Theme.Spacing.md)
                if let node = store.live { RobotRekeyRow(store: store, node: node) }
                link("link", "robot.hub.pairing") { AccountView() }
                if let version = store.live?.firmwareVersion, !version.isEmpty {
                    QuietNote(String(format: lang.s("robot.version"), version)).padding(.top, Theme.Spacing.md)
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.care"))
        .followsRobot(store)
    }

    private func link<Page: View>(_ icon: String, _ titleKey: String,
                                  @ViewBuilder page: @escaping () -> Page) -> some View {
        NavigationLink(destination: page) { SandyRow(icon: icon, title: lang.s(titleKey)) }
            .buttonStyle(.plain)
    }
}

/// Her face: the moods to pick from, the look her screen has, and words or a picture on it.
struct RobotFacePage: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    @ObservedObject var devices: DevicesStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if let node = store.live { RobotNotices(store: store, node: node) }
                if let screen = devices.part(RobotPart.screen) {
                    RobotScreenControls(store: devices, device: screen)
                }
                if let look = devices.part(RobotPart.newLook) { RobotLookSwitch(store: devices, device: look) }
                if store.face != nil { RobotMoods(store: store) }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.mood"))
        .followsRobot(store)
        .onlyWhileOn(store)
    }
}

/// Her voice and her neck.
struct RobotBodyPage: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: RobotStore
    @ObservedObject var devices: DevicesStore

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if let volume = devices.part(RobotPart.volume) { RobotVolume(store: devices, device: volume) }
                if let head = devices.part(RobotPart.head) {
                    SandyGroup(title: lang.s("robot.control.neck")) { NeckDial(store: devices, device: head) }
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.voiceAndNeck"))
        .followsRobot(store)
        .onlyWhileOn(store)
    }
}

extension DevicesStore {
    /// The board that speaks: the robot.
    var robotNode: NodeItem? { nodes.first { $0.capabilities.contains("audio") } }

    func part(_ name: String) -> DeviceItem? { robotDevices.first { $0.name == name } }

    /// The page that moves a board to another network, reading the boards afresh after the try.
    func wifiPage(_ node: NodeItem, _ api: APIClient) -> NodeWiFiView {
        NodeWiFiView(node: node, onFinished: {
            await self.load(api: api)
            return self.nodes.first { $0.id == node.id }
        })
    }
}

private struct RobotPulse: ViewModifier {
    @EnvironmentObject private var state: AppState
    @Environment(\.scenePhase) private var scenePhase
    let store: RobotStore

    /// A pulse every five seconds while the page is shown and the app is in front.
    func body(content: Content) -> some View {
        content.task(id: scenePhase) {
            if scenePhase == .active { await store.follow(api: state.api) }
        }
    }
}

private struct WhileOn: ViewModifier {
    @EnvironmentObject private var lang: LanguageManager
    @ObservedObject var store: RobotStore

    /// She went off while the page was open: its controls dim and do nothing.
    func body(content: Content) -> some View {
        let on = store.live?.online ?? true
        content
            .opacity(on ? 1 : 0.4)
            .disabled(!on)
            .accessibilityHint(on ? "" : lang.s("robot.status.offline"))
    }
}

private extension View {
    func followsRobot(_ store: RobotStore) -> some View { modifier(RobotPulse(store: store)) }
    func onlyWhileOn(_ store: RobotStore) -> some View { modifier(WhileOn(store: store)) }
}
