import SwiftUI

/// Shortcuts to Sandy's features he put on a screen, side by side; each opens its screen.
struct FeatureShortcuts: View {
    @EnvironmentObject var lang: LanguageManager
    let features: [String]

    var body: some View {
        HStack(spacing: Theme.Spacing.sm) {
            ForEach(features, id: \.self) { key in
                NavigationLink { LayoutCatalog.destination(key) } label: {
                    VStack(spacing: 6) {
                        Image(systemName: LayoutCatalog.icon(key))
                            .scaledFont(18, weight: .semibold)
                            .foregroundColor(Theme.Colors.accent)
                        Text(LayoutText.title(.feature(key), lang: lang))
                            .scaledFont(14, weight: .semibold, design: .rounded)
                            .foregroundColor(Theme.Colors.primaryText)
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                    }
                    .frame(maxWidth: .infinity, minHeight: 64)
                    .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                        .fill(Theme.Colors.card))
                }
                .buttonStyle(PressScale())
            }
        }
    }
}

/// An item's name in his language: a section's or a feature's from the table, a device's label.
enum LayoutText {
    @MainActor
    static func title(_ item: LayoutItem, lang: LanguageManager, devices: [DeviceItem] = []) -> String {
        switch item {
        case .section(let key): return lang.s("layout.section." + key)
        case .feature(let key): return lang.s("layout.feature." + key)
        case .device(let name): return devices.first { $0.name == name }?.label ?? name
        }
    }

    @MainActor
    static func icon(_ item: LayoutItem, devices: [DeviceItem]) -> String {
        switch item {
        case .section: return "rectangle.grid.1x2"
        case .feature(let key): return LayoutCatalog.icon(key)
        case .device(let name):
            return devices.first { $0.name == name }.map(DeviceTile.icon) ?? "switch.2"
        }
    }
}

/// «رتّب الصفحة»: what is on the screen, in order (drag to move, swipe or «−» to take off), and
/// what can go on it, a tap each: the screen's own sections he took off, Sandy's features, his
/// devices. «خلص» saves the whole arrangement; «رجّعها زي ما كانت» puts the screen's own back.
struct LayoutEditor: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: ScreenLayoutStore
    let devices: [DeviceItem]

    @State private var items: [String] = []
    @State private var hidden: [String] = []
    @State private var started = false

    var body: some View {
        NavigationStack {
            List {
                Section(lang.s("layout.onScreen")) {
                    ForEach(items, id: \.self) { raw in
                        if let item = LayoutItem(raw) { label(item) }
                    }
                    .onMove { from, to in items.move(fromOffsets: from, toOffset: to) }
                    .onDelete(perform: remove)
                }
                if !addable.isEmpty {
                    Section(lang.s("layout.add")) {
                        ForEach(addable, id: \.self) { item in
                            Button {
                                Haptics.play(.selection)
                                withAnimation { add(item) }
                            } label: {
                                HStack {
                                    label(item)
                                    Spacer(minLength: 0)
                                    Image(systemName: "plus.circle.fill")
                                        .foregroundColor(Theme.Colors.accent)
                                }
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                Section {
                    Button(role: .destructive) {
                        Task {
                            await store.reset(api: state.api)
                            dismiss()
                        }
                    } label: {
                        Text(lang.s("layout.reset"))
                    }
                }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle(lang.s("layout.title"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("layout.cancel")) { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("layout.done")) {
                        let (keep, off) = (items, hidden)
                        Task { await store.save(api: state.api, items: keep, hidden: off) }
                        dismiss()
                    }
                }
            }
        }
        .onAppear {
            guard !started else { return }
            started = true
            items = store.layout.items
            hidden = store.layout.hidden
        }
    }

    private func label(_ item: LayoutItem) -> some View {
        Label(LayoutText.title(item, lang: lang, devices: devices),
              systemImage: LayoutText.icon(item, devices: devices))
            .font(Theme.Typography.body)
            .foregroundColor(Theme.Colors.primaryText)
    }

    /// What can still go on: sections he took off, features he can see, his devices not on it.
    private var addable: [LayoutItem] {
        let on = Set(items)
        let sections = (LayoutCatalog.sections[store.screen] ?? [])
            .map { LayoutItem.section($0) }
        let features = LayoutCatalog.features
            .filter { LayoutCatalog.available($0, state) }
            .map { LayoutItem.feature($0) }
        let mine = devices.map { LayoutItem.device($0.name) }
        return (sections + features + mine).filter { !on.contains($0.raw) }
    }

    private func add(_ item: LayoutItem) {
        items.append(item.raw)
        hidden.removeAll { $0 == item.raw }
    }

    private func remove(at offsets: IndexSet) {
        for raw in offsets.map({ items[$0] }) where raw.hasPrefix("section:") && !hidden.contains(raw) {
            hidden.append(raw)
        }
        items.remove(atOffsets: offsets)
    }
}
