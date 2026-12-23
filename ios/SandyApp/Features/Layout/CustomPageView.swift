import SwiftUI

/// One of his own pages: whatever he put on it, in his order and sizes, arranged the same way as
/// every page («رتّب الصفحة»). Opened from a link to it on any page. Every built-in part on it is
/// drawn by its own page's code (`ForeignPart`), so this page owns no part of its own.
struct CustomPageView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let pageID: String
    @ObservedObject private var model: PageModel
    @StateObject private var editor: PageEditor
    @StateObject private var devices = DevicesStore()
    @State private var openDevice: DeviceItem?
    @State private var editingDevice: DeviceItem?

    init(pageID: String) {
        self.pageID = pageID
        _model = ObservedObject(wrappedValue: LayoutStore.shared.model(pageID))
        _editor = StateObject(wrappedValue: PageEditor(pageID: pageID))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                if model.page.components.isEmpty && !editor.isEditing {
                    LivelyEmptyState(line: lang.s("layout.emptyPage"))
                }
                PageCanvas(model: model, editor: editor, devices: devices, family: "",
                           part: { _ in EmptyView() },
                           openDevice: { openDevice = $0 }, editDevice: { editingDevice = $0 })
            }
            .padding(.horizontal, Theme.Spacing.lg)
            .padding(.bottom, Theme.Spacing.xl)
        }
        .background(SandyBackground())
        .navigationTitle(model.page.title)
        .task { await devices.load(api: state.api) }
        .refreshOnReturn { await devices.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await devices.load(api: state.api) }
        }
        // Deleted (here, by talk or on another phone): nothing left to show.
        .onChange(of: LayoutStore.shared.doc.page(pageID) == nil) { _, gone in if gone { dismiss() } }
        .sheet(item: $openDevice) { device in
            DeviceDetailSheet(name: device.name, store: devices, edit: { editingDevice = $0 })
                .environmentObject(state)
                .environmentObject(lang)
        }
        .sheet(item: $editingDevice) { device in
            DeviceSheet(nodes: devices.nodes, existing: device) { draft in
                try await devices.update(api: state.api, device: device, draft: draft)
            }
            .environmentObject(state)
            .environmentObject(lang)
        }
    }
}
