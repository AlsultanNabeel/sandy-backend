import SwiftUI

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
                QuietNote(lang.s("robot.empty"))
            }
            if !store.scenes.isEmpty { SandyCard(icons: false) { ForEach(store.scenes) { sceneCard($0) } } }
            SandyButton(title: lang.s("robot.add"), systemImage: "plus", weight: .second) { showAdd = true }
        }
        .animation(Animation.sandy.reduced, value: store.scenes.map(\.id))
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
        SandyRow(title: scene.icon + "  " + scene.label, detail: actionsSummary(scene.actions)) {
            if store.applying == scene.name {
                LoadingDots()
            } else {
                Button(lang.s("robot.apply")) { Task { await store.apply(api: state.api, scene: scene) } }
                    .buttonStyle(.sandy(.link, wide: false))
            }
        }
        .contextMenu {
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
        SandySheet(title: scene?.label ?? lang.s("robot.add"),
                   action: SheetAction(title: lang.s("robot.save"), busy: busy) { Task { await save() } },
                   detents: [.large]) {
            if !err.isEmpty { SandyNotice(err, kind: .gentleWarning) }
            if !isEditing {
                TextField(lang.s("robot.labelPlaceholder"), text: $label).sandyField()
                TextField(lang.s("robot.namePlaceholder"), text: $name).sandyField()
            }
            ForEach($actions) { $act in actionRow($act) }
            if devices.isEmpty {
                SandyNotice(lang.s("robot.noDevices"), kind: .gentleWarning)
            } else {
                SandyButton(title: lang.s("robot.addAction"), systemImage: "plus", weight: .second) {
                    actions.append(Self.firstAction(devices[0]))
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
            .tint(Theme.Colors.ice)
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
                .tint(Theme.Colors.ice)
            } else {
                TextField("0", text: act.value)
                    .keyboardType(.default)
                    .multilineTextAlignment(.center)
                    .sandyField()
            }
            Spacer(minLength: 0)
            Button {
                actions.removeAll { $0.id == act.wrappedValue.id }
            } label: {
                Image(systemName: "minus.circle").bareButton()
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
