import SwiftUI

/// اليوم, the screen the app opens to: her with his day in a line, the one field that takes
/// anything, four ways in, and under them his built-in page `today` (`UI_CUSTOMIZATION.md`) in his
/// order: what waits for his answer, his day, and whatever else he put there. Someone who has
/// nothing in it yet finds three things to start with instead.
///
/// `TodayView(only:)` draws one of its parts by itself on another page (`ForeignPart`), with the
/// day's own data and editing, so a part works the same wherever he places it.
struct TodayView: View {
    /// A robot is linked (a board that speaks), and devices of his home are there: what «اليوم» last
    /// read, so their shortcuts show at once.
    static let hasRobotKey = "today.hasRobot"
    static let hasHomeKey = "today.hasHome"
    /// Something of his was on Today once: from then on it is his day, not a first visit.
    static let usedKey = "today.used"

    @StateObject private var day: DayStore

    init(only: String? = nil) {
        _day = StateObject(wrappedValue: DayStore(only: only))
    }

    var body: some View {
        if let part = day.only { LonePart(key: part, day: day) } else { TodayPage(day: day) }
    }

    /// The page's title: a greeting by the hour.
    static func greetingKey(hour: Int = Calendar.current.component(.hour, from: Date())) -> String {
        switch hour {
        case 4..<12: return "today.morning"
        case 12..<17: return "today.afternoon"
        default: return "today.evening"
        }
    }
}

/// One part of the day on another of his pages.
private struct LonePart: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let key: String
    @ObservedObject var day: DayStore
    @State private var opened: OpenedDay?
    @State private var showsAll = false

    var body: some View {
        // The stack is there before the part has anything to show: the load hangs on it.
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
            DayPart(key: key, day: day, opened: $opened) { showsAll = true }
        }
        .navigationDestination(isPresented: $showsAll) { WholeDayPage(day: day) }
        .followsDay(day, state)
        .dayCard($opened, day, api: state.api, lang: lang)
    }
}

private struct TodayPage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @ObservedObject private var page = LayoutStore.shared.model("today")
    @StateObject private var editor = PageEditor(pageID: "today")
    @StateObject private var weather = WeatherStore()
    @AppStorage(TodayView.usedKey) private var used = false
    @State private var opened: OpenedDay?
    @State private var showsAll = false

    /// Read, and nothing of his is in it, now or ever before.
    private var isNew: Bool { !used && day.hasLoaded && day.isBlank }

    var body: some View {
        DevicePage(devices: day.devices) { open, edit in
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                    if !editor.isEditing { top }
                    if isNew { StartHere() } else { arranged(open, edit) }
                }
                .padding(.horizontal, Theme.Spacing.lg)
                .padding(.bottom, Theme.Spacing.xl)
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .background(SandyBackground())
        .navigationTitle(lang.s(isNew ? "today.hello" : TodayView.greetingKey()))
        .toolbarTitleDisplayMode(.inlineLarge)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) { weatherButton }
            AccountButton()
        }
        .navigationDestination(isPresented: $showsAll) { WholeDayPage(day: day) }
        .followsDay(day, state)
        .task { await weather.load(api: state.api) }
        .pullToRefresh { await day.reload(state) }
        .dayCard($opened, day, api: state.api, lang: lang)
        .onChange(of: day.hasLoaded && !day.isBlank, initial: true) { _, his in if his { used = true } }
        .animation(Animation.sandy.reduced, value: isNew)
    }

    /// Her and his day in a line, the field, and the four ways in.
    private var top: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
            VStack(spacing: 0) {
                DayHead(day: day, isNew: isNew)
                AskBar()
            }
            if day.offline { OfflineBanner() }
            if !isNew { WaysIn() }
        }
    }

    /// His page in his order. His home stands after the parts of the day, before what else he put
    /// there.
    private func arranged(_ open: @escaping (DeviceItem) -> Void,
                          _ edit: @escaping (DeviceItem) -> Void) -> some View {
        PageCanvas(model: page, editor: editor, devices: day.devices, family: "today",
                   part: { key in
                       DayPart(key: key, day: day, opened: $opened, inToday: !editor.isEditing) { showsAll = true }
                   },
                   afterParts: { HomeGlance(store: day.devices, open: open, edit: edit) },
                   openDevice: open, editDevice: edit)
    }

    private var weatherButton: some View {
        NavigationLink { WeatherView() } label: {
            if let now = weather.snapshot?.tempC, !now.isEmpty {
                Text(verbatim: now + "°")
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.eye)
                    .frame(width: 40, height: 40)
                    .background(Circle().fill(Theme.Colors.surface1))
                    .frame(minWidth: 44, minHeight: 44)
            } else {
                Image(systemName: "cloud.sun").cornerButton()
            }
        }
        .accessibilityLabel(lang.s("layout.feature.weather"))
        .accessibilityValue(weather.snapshot?.tempC ?? "")
    }
}

/// Her beside his day in a line: what is left, and the next thing. She stands behind the field.
private struct DayHead: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    let isNew: Bool

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            // A minute passes and the next thing is another one.
            TimelineView(.periodic(from: .now, by: 60)) { _ in
                let said = isNew ? (lang.s("today.new"), lang.s("today.newHow")) : day.said(lang)
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text(verbatim: said.0)
                        .font(Theme.Typography.heading)
                        .foregroundColor(Theme.Colors.eye)
                        .contentTransition(.numericText())
                    if !said.1.isEmpty {
                        Text(verbatim: said.1)
                            .font(Theme.Typography.quiet)
                            .foregroundColor(Theme.Colors.quiet)
                            .lineLimit(3)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .animation(Animation.sandy.reduced, value: said.0)
            }
            .frame(maxHeight: .infinity)
            .accessibilityElement(children: .combine)
            SandyFigure(size: 150, mood: isNew || day.isClear ? "happy" : "idle")
                .padding(.bottom, -Theme.Spacing.gap)
                .accessibilityHidden(true)
        }
        .frame(minHeight: 148)
    }
}

/// The four things he opens most, and the way to everything else she can do.
private struct WaysIn: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared

    var body: some View {
        let shopping = kinds.kindOrBare("shopping", .list)
        HStack(alignment: .top, spacing: Theme.Spacing.gap) {
            way("cart", shopping.label(lang.lang)) { ItemsView(kind: shopping) }
            way("creditcard", lang.s("layout.feature.expenses")) { SpendingPage() }
            way("bell", lang.s("blocks.reminders")) { SchedulesView() }
            way("square.grid.2x2", lang.s("everything.short")) { EverythingView() }
        }
    }

    private func way<Page: View>(_ icon: String, _ title: String, @ViewBuilder page: @escaping () -> Page) -> some View {
        NavigationLink(destination: page) {
            VStack(spacing: Theme.Spacing.sm) {
                Image(systemName: icon)
                    .symbol(24)
                    .foregroundColor(Theme.Colors.ice)
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .cardSurface()
                Text(verbatim: title)
                    .font(Theme.Typography.quiet)
                    .foregroundColor(Theme.Colors.text)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
    }
}

/// «ابدأ من هون»: three things to do first, for someone with nothing in the app yet.
private struct StartHere: View {
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        CardGroup(title: lang.s("today.start")) {
            Button { ChatPrefill.shared.open(lang.s("today.start.reminderWords") + " ") } label: {
                SandyRow(icon: "bell", title: lang.s("today.start.reminder"))
            }
            Button { DeepLinkRouter.shared.ask(.home) } label: {
                SandyRow(icon: "house", title: lang.s("today.start.device"))
            }
            NavigationLink { EverythingView() } label: {
                SandyRow(icon: "sparkles", title: lang.s("today.start.everything"))
            }
        }
        .buttonStyle(.row)
    }
}

/// «بيتك»: the first two of his devices as they stand, and the way to all of them.
private struct HomeGlance: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: DevicesStore
    let open: (DeviceItem) -> Void
    let edit: (DeviceItem) -> Void

    var body: some View {
        if !store.homeDevices.isEmpty {
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                GroupHead(title: lang.s("today.home")) {
                    GroupMore(title: lang.s("today.all")) { DeepLinkRouter.shared.ask(.home) }
                }
                DeviceTileRows(devices: Array(store.homeDevices.prefix(2)), store: store, open: open, edit: edit)
            }
        }
    }
}
