import SwiftUI

/// One row of a page: each component gets its span's share of the width, with no
/// `GeometryReader` (`UI_CUSTOMIZATION.md` 2.1). A row that is not full leaves the rest empty.
struct SpanRow: Layout {
    let spans: [Int]
    let spacing: CGFloat

    private func widths(_ total: CGFloat) -> [CGFloat] {
        let columns = CGFloat(ComponentCatalog.columns)
        let unit = max(0, (total - spacing * (columns - 1)) / columns)
        return spans.map { span in
            let s = CGFloat(min(ComponentCatalog.columns, max(1, span)))
            return unit * s + spacing * (s - 1)
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let total = proposal.width ?? 360
        let w = widths(total)
        var height: CGFloat = 0
        for (i, view) in subviews.enumerated() where i < w.count {
            height = max(height, view.sizeThatFits(ProposedViewSize(width: w[i], height: nil)).height)
        }
        return CGSize(width: total, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let w = widths(bounds.width)
        var x = bounds.minX
        for (i, view) in subviews.enumerated() where i < w.count {
            view.place(at: CGPoint(x: x, y: bounds.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: w[i], height: nil))
            x += w[i] + spacing
        }
    }
}

/// A page drawn from his layout (`PageModel`) in rows by span; in customize mode, the editor's
/// draft with every component editable. The host draws its own built-in parts (`part`); a part
/// of another page is drawn by that page's code (`ForeignPart`), a feature as its shortcut, a
/// device as its square, his page as a link to it.
struct PageCanvas<Part: View>: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var model: PageModel
    @ObservedObject var editor: PageEditor
    @ObservedObject var devices: DevicesStore
    /// The built-in page whose parts this host draws itself ("" for none).
    let family: String
    @ViewBuilder let part: (String) -> Part
    let openDevice: (DeviceItem) -> Void
    let editDevice: (DeviceItem) -> Void

    var body: some View {
        let draft = editor.page
        let page = draft ?? model.page
        let editing = draft != nil
        let gap: CGFloat = page.density == .compact ? Theme.Spacing.sm : 12
        VStack(alignment: .leading, spacing: page.density == .compact ? Theme.Spacing.md : Theme.Spacing.lg) {
            if editing { CustomizeBar(editor: editor) }
            ForEach(GridPacker.rows(shown(page, editing: editing), span: width)) { row in
                SpanRow(spans: row.spans, spacing: gap) {
                    ForEach(row.items) { c in
                        EditableCell(component: c, editing: editing, editor: editor,
                                     title: LayoutText.title(c, lang: lang, devices: devices.devices,
                                                             doc: editor.draft),
                                     icon: LayoutText.icon(c, devices: devices.devices, doc: editor.draft),
                                     dimmed: c.hidden || !canShow(c)) {
                            content(c, editing: editing)
                        }
                    }
                }
            }
            if editing {
                EndDropZone(editor: editor)
            } else {
                arrangeButton
            }
        }
        .sheet(item: $editor.settingsFor) { c in
            ComponentSettingsSheet(editor: editor, componentID: c.id, devices: devices.devices)
                .environmentObject(state)
                .environmentObject(lang)
        }
        .sheet(isPresented: $editor.picking) {
            ComponentPicker(editor: editor, devices: devices.devices)
                .environmentObject(state)
                .environmentObject(lang)
        }
        .sheet(isPresented: $editor.managingPages) {
            PagesSheet(editor: editor)
                .environmentObject(state)
                .environmentObject(lang)
        }
    }

    /// Outside editing: what he has not hidden and can see. Editing: everything, the rest dimmed.
    private func shown(_ page: LayoutPage, editing: Bool) -> [LayoutComponent] {
        editing ? page.components : page.visible.filter(canShow)
    }

    private func canShow(_ c: LayoutComponent) -> Bool {
        switch c.kind {
        case .feature: return LayoutCatalog.available(c.ref, state)
        case .device: return device(c.ref) != nil
        case .page: return (editor.draft ?? LayoutStore.shared.doc).page(c.ref) != nil
        case .section: return true
        }
    }

    private func device(_ name: String) -> DeviceItem? {
        devices.devices.first { $0.name == name }
    }

    /// A component's width; a device's own width is the whole row for a remote whose buttons
    /// don't fit half of one (`DeviceTile.isWide`), unless he keeps it to its main buttons.
    private func width(_ c: LayoutComponent) -> Int {
        GridPacker.resolved(c) { name in
            guard let d = device(name) else { return false }
            return DeviceTile.isWide(d) && c.config["controls"] != "main"
        }
    }

    @ViewBuilder
    private func content(_ c: LayoutComponent, editing: Bool) -> some View {
        switch c.kind {
        case .section:
            if ComponentCatalog.sectionHome(c.ref) == family {
                part(c.ref)
            } else {
                ForeignPart(key: c.ref)
            }
        case .feature:
            NavigationLink { LayoutCatalog.destination(c.ref) } label: {
                ShortcutFace(title: LayoutText.title(c, lang: lang), icon: LayoutCatalog.icon(c.ref),
                             style: c.style, height: c.height, iconSize: c.iconSize)
            }
            .buttonStyle(PressScale())
        case .device:
            if let d = device(c.ref) {
                DeviceTile(device: d, store: devices, open: { openDevice(d) }, edit: { editDevice(d) },
                           mainOnly: c.config["controls"] == "main")
                    .frame(minHeight: c.height == .large ? 160 : nil, alignment: .top)
            } else if editing {
                ShortcutFace(title: c.ref, icon: "switch.2", style: .tile, height: .regular, iconSize: c.iconSize)
            }
        case .page:
            NavigationLink { CustomPageView(pageID: c.ref) } label: {
                ShortcutFace(title: LayoutText.title(c, lang: lang, doc: editor.draft),
                             icon: LayoutText.icon(c, doc: editor.draft),
                             style: c.style, height: c.height, iconSize: c.iconSize)
            }
            .buttonStyle(PressScale())
        }
    }

    /// «رتّب الصفحة»: what is on this page, where and how big is his.
    private var arrangeButton: some View {
        Button { editor.begin() } label: {
            Label(lang.s("layout.edit"), systemImage: "slider.horizontal.3")
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.plain)
    }
}

/// A component as customize mode shows it: its live content, untouchable so a drag never
/// presses a button in it, with an outline, a remove button, a settings button and a mark when
/// hidden. Dragged by its id onto another (it lands before that one, which shows a bar where).
/// Outside customize mode it is the content and nothing else.
struct EditableCell<Content: View>: View {
    @EnvironmentObject var lang: LanguageManager
    let component: LayoutComponent
    let editing: Bool
    @ObservedObject var editor: PageEditor
    let title: String
    let icon: String
    let dimmed: Bool
    @ViewBuilder let content: () -> Content
    @State private var targeted = false

    var body: some View {
        if editing {
            content()
                .allowsHitTesting(false)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .topLeading)
                .opacity(dimmed ? 0.35 : 1)
                .overlay { chrome }
                .contentShape(Rectangle())
                .draggable(component.id) {
                    Label(title, systemImage: icon)
                        .padding(Theme.Spacing.sm)
                        .background(Capsule().fill(Theme.Colors.card))
                }
                .dropDestination(for: String.self) { ids, _ in
                    guard let moving = ids.first else { return false }
                    Haptics.play(.selection)
                    editor.drop(moving, before: component.id)
                    return true
                } isTargeted: { targeted = $0 }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(title)
                .accessibilityHint(lang.s(component.hidden ? "layout.a11y.hidden" : "layout.a11y.hint"))
                .accessibilityAction(named: lang.s("layout.moveUp")) { editor.nudge(component.id, by: -1) }
                .accessibilityAction(named: lang.s("layout.moveDown")) { editor.nudge(component.id, by: 1) }
                .accessibilityAction(named: lang.s("layout.settings")) { editor.settingsFor = component }
                .accessibilityAction(named: lang.s("layout.remove")) { editor.remove(component.id) }
        } else {
            content()
        }
    }

    private var chrome: some View {
        ZStack(alignment: .top) {
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(targeted ? Theme.Colors.accent : Theme.Colors.border,
                              style: StrokeStyle(lineWidth: targeted ? 2 : 1, dash: targeted ? [] : [5, 4]))
                .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .fill(Theme.Colors.accent.opacity(targeted ? 0.10 : 0.03)))
            HStack(alignment: .top, spacing: Theme.Spacing.xs) {
                Button { withAnimation(.snappy) { editor.remove(component.id) } } label: {
                    Image(systemName: "minus.circle.fill")
                        .scaledFont(20, weight: .semibold)
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(Theme.Colors.onFill, Theme.Colors.danger)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .accessibilityHidden(true)
                if component.hidden {
                    Image(systemName: "eye.slash").scaledFont(13).foregroundColor(Theme.Colors.secondaryText)
                        .padding(.top, 14)
                }
                Text(title)
                    .scaledFont(11, weight: .semibold, design: .rounded)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .lineLimit(1)
                    .padding(.top, 14)
                Spacer(minLength: 0)
                Button { editor.settingsFor = component } label: {
                    Image(systemName: "slider.horizontal.3")
                        .scaledFont(15, weight: .semibold)
                        .foregroundColor(Theme.Colors.accent)
                        .frame(minWidth: 44, minHeight: 44)
                }
                .accessibilityHidden(true)
            }
            // Where a dropped component lands: before this one, so a bar on its leading edge.
            if targeted {
                HStack {
                    Capsule().fill(Theme.Colors.accent).frame(width: 4)
                    Spacer(minLength: 0)
                }
                .padding(.vertical, Theme.Spacing.sm)
                .allowsHitTesting(false)
            }
        }
    }
}

/// The end of a page in customize mode: dropped here, a component goes last.
struct EndDropZone: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var editor: PageEditor
    @State private var targeted = false

    var body: some View {
        Label(lang.s("layout.dropHere"), systemImage: "arrow.down.to.line")
            .font(Theme.Typography.caption)
            .foregroundColor(targeted ? Theme.Colors.accent : Theme.Colors.tertiaryText)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(targeted ? Theme.Colors.accent : Theme.Colors.border,
                              style: StrokeStyle(lineWidth: 1, dash: [5, 4])))
            .dropDestination(for: String.self) { ids, _ in
                guard let moving = ids.first else { return false }
                editor.drop(moving, before: nil)
                return true
            } isTargeted: { targeted = $0 }
    }
}

/// Customize mode's controls, on top of the page: cancel, undo, redo, add, his pages, done.
struct CustomizeBar: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var editor: PageEditor

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Button(lang.s("layout.cancel")) { withAnimation(.snappy) { editor.cancel() } }
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(minHeight: 44)
            Spacer(minLength: 0)
            icon("arrow.uturn.backward", "layout.undo", enabled: editor.canUndo) { editor.undo() }
            icon("arrow.uturn.forward", "layout.redo", enabled: editor.canRedo) { editor.redo() }
            icon("plus", "layout.add", enabled: true) { editor.picking = true }
            icon("square.stack", "layout.pages", enabled: true) { editor.managingPages = true }
            Spacer(minLength: 0)
            Button(lang.s("layout.done")) { withAnimation(.snappy) { editor.done(api: state.api) } }
                .font(Theme.Typography.button)
                .foregroundColor(Theme.Colors.accent)
                .frame(minHeight: 44)
        }
        .padding(.horizontal, Theme.Spacing.md)
        .background(Capsule().fill(Theme.Colors.card))
        .confirmationDialog(lang.s("layout.changedMeanwhile"), isPresented: $editor.changedMeanwhile,
                            titleVisibility: .visible) {
            Button(lang.s("layout.keepMine")) { withAnimation(.snappy) { editor.keepMine(api: state.api) } }
            Button(lang.s("layout.takeLatest"), role: .destructive) { withAnimation(.snappy) { editor.cancel() } }
        }
    }

    private func icon(_ name: String, _ key: String, enabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: name)
                .scaledFont(16, weight: .semibold)
                .frame(minWidth: 44, minHeight: 44)
        }
        .disabled(!enabled)
        .foregroundColor(enabled ? Theme.Colors.primaryText : Theme.Colors.tertiaryText)
        .accessibilityLabel(lang.s(key))
    }
}
