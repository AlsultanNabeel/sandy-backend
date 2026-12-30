import SwiftUI

/// اليوم: the one thing that comes next, said by her («الجاي · بعد ساعتين»), and the way to the rest
/// of the day under it. His profile and the weather are in the corners.
///
/// The day itself is the built-in page `today` (`UI_CUSTOMIZATION.md`), drawn by `RestOfDayPage`.
/// `TodayView(only:)` draws one of its parts by itself on another page (`ForeignPart`), with the
/// day's own data and editing, so a part works the same wherever he places it.
struct TodayView: View {
    /// A robot is linked (a board that speaks), and devices of his home are there: what «اليوم» last
    /// read, so their shortcuts show at once.
    static let hasRobotKey = "today.hasRobot"
    static let hasHomeKey = "today.hasHome"

    @StateObject private var day: DayStore

    init(only: String? = nil) {
        _day = StateObject(wrappedValue: DayStore(only: only))
    }

    var body: some View {
        if let part = day.only { LonePart(key: part, day: day) } else { NextStage(day: day) }
    }
}

/// One part of the day on another of his pages.
private struct LonePart: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    let key: String
    @ObservedObject var day: DayStore
    @State private var opened: OpenedDay?

    var body: some View {
        // The stack is there before the part has anything to show: the load hangs on it.
        VStack(alignment: .leading, spacing: Theme.Spacing.lg) { DayPart(key: key, day: day, opened: $opened) }
            .followsDay(day, state)
            .dayCard($opened, day, api: state.api, lang: lang)
    }
}

/// Today's first view: her, and the next thing.
private struct NextStage: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var day: DayStore
    @ObservedObject private var rest = RestOfDay.shared
    @ObservedObject private var page = LayoutStore.shared.model("today")
    @StateObject private var weather = WeatherStore()
    @State private var opened: OpenedDay?
    @State private var showProfile = false
    @State private var height: CGFloat = 0

    /// The next thing, unless he took it off his day.
    private var next: NextUp? {
        page.page.visible.contains { $0.kind == .section && $0.ref == "up_next" } ? day.upNext(lang) : nil
    }

    var body: some View {
        ScrollView {
            VStack(spacing: Theme.Spacing.lg) {
                SandyScene()
                words.padding(.horizontal, Theme.Spacing.lg)
                Spacer(minLength: 0)
                more
            }
            .frame(minHeight: height)
        }
        .scrollBounceBehavior(.basedOnSize)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        .overlay(alignment: .top) { corners }
        .background(SandyBackground())
        .toolbar(.hidden, for: .navigationBar)
        .followsDay(day, state)
        .task { await weather.load(api: state.api) }
        .pullToRefresh { await day.reload(state) }
        .navigationDestination(isPresented: $rest.isOpen) { RestOfDayPage(day: day) }
        .sheet(isPresented: $showProfile) { NavigationStack { ProfileView() } }
        .dayCard($opened, day, api: state.api, lang: lang)
    }

    private var corners: some View {
        HStack {
            Button { showProfile = true } label: { Image(systemName: "person").cornerButton() }
                .buttonStyle(PressScale())
                .accessibilityLabel(lang.s("today.profile"))
            Spacer()
            NavigationLink { WeatherView() } label: {
                if let now = weather.snapshot?.tempC, !now.isEmpty {
                    Text(verbatim: now + "°")
                        .font(Theme.Typography.strong)
                        .foregroundColor(Theme.Colors.eye)
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                } else {
                    Image(systemName: "cloud.sun").cornerButton()
                }
            }
            .buttonStyle(PressScale())
            .accessibilityLabel(lang.s("layout.feature.weather"))
            .accessibilityValue(weather.snapshot?.tempC ?? "")
        }
        .padding(.horizontal, Theme.Spacing.md)
    }

    @ViewBuilder private var words: some View {
        if day.isFirstLoad {
            LoadingDots()
        } else if let next {
            VStack(spacing: Theme.Spacing.lg) {
                Button { opened = OpenedDay(next.moment.source) } label: {
                    TimelineView(.periodic(from: .now, by: 30)) { context in
                        StageWords(caption: next.caption(context.date), title: next.moment.text, line: next.clock)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(PressScale())
                if next.canFinish {
                    SandyButton(title: lang.s("today.finish"), wide: false) {
                        day.done(next.moment.source, api: state.api)
                    }
                }
                offline
            }
            .animation(Animation.sandy.reduced, value: next.moment.id)
        } else {
            VStack(spacing: Theme.Spacing.lg) {
                if day.moments.isEmpty && day.anytime.isEmpty {
                    StageWords(title: lang.s("today.nothingLeft"), line: lang.s("today.rest"))
                } else {
                    StageWords(title: day.line(lang))
                }
                offline
            }
        }
    }

    @ViewBuilder private var offline: some View {
        if day.offline { OfflineBanner() }
    }

    /// «كمان ٣ لليوم»: the rest of the day.
    private var more: some View {
        let count = day.more(besides: next != nil, hub: state.showsHub)
        return Button { rest.isOpen = true } label: {
            HStack(spacing: Theme.Spacing.sm) {
                Text(count > 0 ? String(format: lang.s("today.more"), AppLocale.number(count))
                               : lang.s("today.restOfDay"))
                    .contentTransition(.numericText())
                Image(systemName: "chevron.forward").symbol(Theme.Icon.sm)
            }
            .font(Theme.Typography.label)
            .foregroundColor(Theme.Colors.ice)
            .padding(.horizontal, Theme.Spacing.lg)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScale())
        .padding(.bottom, Theme.Spacing.md)
    }
}
