import SwiftUI

/// «زيد عليها»: everything that can go on this page, a tap each, with search: this page's own
/// parts he took off, parts of the other built-in pages, Sandy's features he can see, his devices
/// and his pages. Anything can go on twice; each tap is a new instance.
struct ComponentPicker: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var editor: PageEditor
    let devices: [DeviceItem]
    @State private var search = ""

    private struct PickGroup: Identifiable {
        let id: String
        let items: [LayoutComponent]
    }

    private var groups: [PickGroup] {
        let doc = editor.draft ?? LayoutStore.shared.doc
        let placed = Set(doc.pages.flatMap { $0.components.filter { $0.kind == .section }.map(\.ref) })
        let home = ComponentCatalog.sections[editor.pageID] ?? []
        let others = ComponentCatalog.builtinPages.filter { $0 != editor.pageID }
            .flatMap { ComponentCatalog.sections[$0] ?? [] }
        func make(_ kind: ComponentKind, _ refs: [String]) -> [LayoutComponent] {
            refs.map { ComponentCatalog.make(kind, $0, id: "pick_" + kind.rawValue + "_" + $0) }
        }
        let all = [
            PickGroup(id: "layout.pick.thisPage", items: make(.section, home.filter { !placed.contains($0) })),
            PickGroup(id: "layout.pick.features",
                  items: make(.feature, ComponentCatalog.features.filter { LayoutCatalog.available($0, state) })),
            PickGroup(id: "layout.pick.devices", items: make(.device, devices.map(\.name))),
            PickGroup(id: "layout.pick.pages",
                  items: make(.page, doc.customPages.map(\.id).filter { $0 != editor.pageID })),
            PickGroup(id: "layout.pick.otherPages", items: make(.section, others)),
        ]
        let q = search.trimmingCharacters(in: .whitespaces)
        return all.map { group in
            PickGroup(id: group.id, items: q.isEmpty ? group.items : group.items.filter {
                LayoutText.title($0, lang: lang, devices: devices, doc: doc).localizedCaseInsensitiveContains(q)
            })
        }
        .filter { !$0.items.isEmpty }
    }

    var body: some View {
        NavigationStack {
            List {
                ForEach(groups) { group in
                    Section(lang.s(group.id)) {
                        ForEach(group.items) { item in
                            Button {
                                Haptics.play(.selection)
                                var placed = item
                                placed.id = LayoutID.component()
                                editor.add(placed)
                                dismiss()
                            } label: {
                                HStack {
                                    Label(LayoutText.title(item, lang: lang, devices: devices, doc: editor.draft),
                                          systemImage: LayoutText.icon(item, devices: devices, doc: editor.draft))
                                        .foregroundColor(Theme.Colors.primaryText)
                                    Spacer(minLength: 0)
                                    Image(systemName: "plus.circle.fill").foregroundColor(Theme.Colors.accent)
                                }
                            }
                        }
                    }
                }
            }
            .searchable(text: $search, prompt: lang.s("layout.pick.search"))
            .navigationTitle(lang.s("layout.add"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("layout.close")) { dismiss() }
                }
            }
        }
    }
}

/// One component's settings, each applied at once to the draft (and undoable): its width, height,
/// look and icon size where its kind has them, a new row, his own name for it, a device's
/// buttons, then duplicate, hide, move to another page and remove.
struct ComponentSettingsSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var editor: PageEditor
    let componentID: String
    let devices: [DeviceItem]
    @State private var label = ""

    private var component: LayoutComponent? { editor.draft?.component(componentID) }

    var body: some View {
        NavigationStack {
            Form {
                if let c = component {
                    let caps = ComponentCatalog.caps(c.kind)
                    Section(lang.s("layout.size")) {
                        Picker(lang.s("layout.width"), selection: binding(c.span) { v, doc in
                            try doc.resize(componentID, span: v)
                        }) {
                            if c.kind == .device { Text(lang.s("layout.width.auto")).tag(0) }
                            ForEach(ComponentCatalog.spans(c.kind), id: \.self) { span in
                                Text(lang.s("layout.width.\(span)")).tag(span)
                            }
                        }
                        if caps.heights.count > 1 {
                            Picker(lang.s("layout.height"), selection: binding(c.height) { v, doc in
                                try doc.resize(componentID, height: v)
                            }) {
                                ForEach(caps.heights, id: \.self) { h in
                                    Text(lang.s("layout.height." + h.rawValue)).tag(h)
                                }
                            }
                            .pickerStyle(.segmented)
                        }
                        if caps.styles.count > 1 {
                            Picker(lang.s("layout.style"), selection: binding(c.style) { v, doc in
                                try doc.resize(componentID, style: v)
                            }) {
                                ForEach(caps.styles, id: \.self) { Text(lang.s("layout.style." + $0.rawValue)).tag($0) }
                            }
                        }
                        if caps.hasIcon {
                            Picker(lang.s("layout.icon"), selection: binding(c.iconSize) { v, doc in
                                try doc.resize(componentID, iconSize: v)
                            }) {
                                ForEach(IconSize.allCases, id: \.self) { size in
                                    Text(lang.s("layout.icon." + size.rawValue)).tag(size)
                                }
                            }
                            .pickerStyle(.segmented)
                        }
                        Toggle(lang.s("layout.newline"), isOn: binding(c.newline) { v, doc in
                            try doc.resize(componentID, newline: v)
                        })
                    }
                    if c.kind != .section {
                        Section(lang.s("layout.name")) {
                            TextField(LayoutText.title(c, lang: lang, devices: devices, doc: editor.draft)
                                      .replacingOccurrences(of: "\n", with: " "), text: $label)
                                .onSubmit { editor.edit { try $0.configure(componentID, "label", label) } }
                        }
                    }
                    if c.kind == .device {
                        Section {
                            let controls = c.config["controls"] ?? "all"
                            Picker(lang.s("layout.controls"), selection: binding(controls) { v, doc in
                                try doc.configure(componentID, "controls", v == "all" ? nil : v)
                            }) {
                                Text(lang.s("layout.controls.all")).tag("all")
                                Text(lang.s("layout.controls.main")).tag("main")
                            }
                        }
                    }
                    Section {
                        Button(lang.s("layout.duplicate")) {
                            editor.edit { _ = try $0.duplicate(componentID) }
                            dismiss()
                        }
                        Button(lang.s(c.hidden ? "layout.unhide" : "layout.hide")) {
                            editor.edit { try $0.setHidden(componentID, !c.hidden) }
                        }
                        Menu(lang.s("layout.moveTo")) {
                            ForEach(otherPages) { page in
                                Button(pageTitle(page)) {
                                    editor.edit { try $0.move(componentID, to: page.id) }
                                    dismiss()
                                }
                            }
                        }
                        .disabled(otherPages.isEmpty)
                        Button(lang.s("layout.remove"), role: .destructive) {
                            editor.remove(componentID)
                            dismiss()
                        }
                    }
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("layout.done")) {
                        saveLabel()
                        dismiss()
                    }
                }
            }
            .onAppear { label = component?.config["label"] ?? "" }
            .onDisappear(perform: saveLabel)
        }
        .presentationDetents([.medium, .large])
    }

    private func saveLabel() {
        guard let c = component, (c.config["label"] ?? "") != label.trimmingCharacters(in: .whitespaces) else { return }
        editor.edit { try $0.configure(componentID, "label", label.trimmingCharacters(in: .whitespaces)) }
    }

    private var otherPages: [LayoutPage] {
        (editor.draft?.pages ?? []).filter { $0.id != editor.pageID }
    }

    private func pageTitle(_ page: LayoutPage) -> String {
        page.kind == .custom ? page.title : lang.s("layout.page." + page.id)
    }

    /// A control bound to one value of the component: a change is one undoable edit.
    private var title: String {
        component.map { LayoutText.title($0, lang: lang, devices: devices, doc: editor.draft) } ?? ""
    }

    private func binding<V: Equatable>(_ value: V,
                                       _ apply: @escaping (V, inout LayoutDocument) throws -> Void) -> Binding<V> {
        Binding(get: { value }, set: { new in
            guard new != value else { return }
            editor.edit { try apply(new, &$0) }
        })
    }
}

/// «صفحاتي»: his own pages, to make, open, rename, reorder and delete; and putting this page, or
/// every page, back as it started. Each change goes to the draft like any other edit.
struct PagesSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var editor: PageEditor
    @State private var newTitle = ""
    @State private var renaming: LayoutPage?
    @State private var renameTo = ""

    private var pages: [LayoutPage] { editor.draft?.customPages ?? [] }

    var body: some View {
        NavigationStack {
            List {
                Section(lang.s("layout.pages.new")) {
                    HStack {
                        TextField(lang.s("layout.pages.name"), text: $newTitle)
                            .onSubmit(create)
                        Button(lang.s("layout.pages.create"), action: create)
                            .disabled(newTitle.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
                if !pages.isEmpty {
                    Section(lang.s("layout.pages.mine")) {
                        ForEach(pages) { page in
                            Label(page.title, systemImage: page.icon.isEmpty ? "square.grid.2x2" : page.icon)
                                .swipeActions(edge: .leading) {
                                    Button(lang.s("layout.pages.rename")) {
                                        renameTo = page.title
                                        renaming = page
                                    }
                                }
                        }
                        .onMove { from, to in
                            guard let first = from.first else { return }
                            let id = pages[first].id
                            editor.edit { try $0.movePage(id, to: to > first ? to - 1 : to) }
                        }
                        .onDelete { offsets in
                            let ids = offsets.map { pages[$0].id }
                            editor.edit { doc in for id in ids { try doc.deletePage(id) } }
                        }
                    }
                }
                Section {
                    Button(lang.s("layout.resetPage"), role: .destructive) {
                        editor.edit { try $0.resetPage(editor.pageID) }
                        dismiss()
                    }
                    Button(lang.s("layout.resetAll"), role: .destructive) {
                        editor.edit { doc in
                            let rev = doc.rev
                            doc = .initial
                            doc.rev = rev
                        }
                        dismiss()
                    }
                }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle(lang.s("layout.pages"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("layout.done")) { dismiss() }
                }
            }
            .alert(lang.s("layout.pages.rename"), isPresented: Binding(get: { renaming != nil },
                                                                     set: { if !$0 { renaming = nil } })) {
                TextField(lang.s("layout.pages.name"), text: $renameTo)
                Button(lang.s("layout.done")) {
                    if let page = renaming {
                        let title = renameTo
                        editor.edit { try $0.renamePage(page.id, to: title) }
                    }
                    renaming = nil
                }
                Button(lang.s("layout.cancel"), role: .cancel) { renaming = nil }
            }
        }
    }

    /// A new page, and a link to it on the page being arranged so it can be opened.
    private func create() {
        let title = newTitle.trimmingCharacters(in: .whitespaces)
        guard !title.isEmpty else { return }
        editor.edit { doc in
            let id = try doc.createPage(title: title)
            try doc.add(ComponentCatalog.make(.page, id), to: editor.pageID)
        }
        newTitle = ""
    }
}
