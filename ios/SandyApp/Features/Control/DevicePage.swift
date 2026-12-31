import SwiftUI

/// Any screen with his devices on it: a device opens on its own page of controls, and from there
/// to be edited.
struct DevicePage<Content: View>: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let devices: DevicesStore
    /// Gets what opens a device and what edits it.
    @ViewBuilder let content: (_ open: @escaping (DeviceItem) -> Void,
                               _ edit: @escaping (DeviceItem) -> Void) -> Content
    @State private var opened: DeviceItem?
    @State private var editing: DeviceItem?

    var body: some View {
        content({ opened = $0 }, { editing = $0 })
            .sheet(item: $opened) { device in
                DeviceDetailSheet(name: device.name, store: devices, edit: { editing = $0 })
                    .environmentObject(state)
                    .environmentObject(lang)
            }
            .sheet(item: $editing) { device in
                DeviceSheet(nodes: devices.nodes, existing: device) { draft in
                    try await devices.update(api: state.api, device: device, draft: draft)
                }
                .environmentObject(state)
                .environmentObject(lang)
            }
    }
}
