import SwiftUI

/// تبويب حياتي — شريط الشهر، قوائمك، وسجلّ كل اللي صار مع بحث وفلتر وملخّص عند الطلب.
struct LifeView: View {
    var body: some View { LogView(isLife: true) }
}

/// My Life's numbers from the server (the whole log), kept on disk, plus what was made
/// on the phone since they were counted.
@MainActor
final class LifeStatsStore: ObservableObject {
    static let shared = LifeStatsStore()
    @Published private var counted: LifeStats?
    private var countedAt = Date.distantPast
    /// Set on the phone and not counted by the server yet.
    @Published private var localBudget: Double?
    /// The lists Sandy keeps from chat («project:<name>»), read with My Life's numbers.
    @Published private(set) var projects: [String] = []

    var stats: LifeStats {
        var out = (counted ?? LifeStats(days: Array(repeating: 0, count: 30), spent: 0, habits: 0,
                                        logged: 0, byCategory: [:], budget: 0))
            .including(LogStore.madeSince(countedAt))
        if let localBudget { out.budget = localBudget }
        return out
    }

    /// Signed out: the next account starts from nothing, not from these numbers.
    func reset() {
        counted = nil
        countedAt = .distantPast
        localBudget = nil
        projects = []
    }

    func setBudget(api: APIClient, _ amount: Double) {
        localBudget = amount
        Task { try? await api.setBudget(amount) }
    }

    /// Called after an expense is added on the phone: a notification when this month's
    /// spending crosses 80% or 100% of the limit.
    func checkBudget(adding amount: Double) {
        let now = stats
        guard let budget = now.budget, budget > 0 else { return }
        let before = now.spent - amount
        for (share, key) in [(1.0, "life.budget.over"), (0.8, "life.budget.near")]
        where before < budget * share && now.spent >= budget * share {
            NotificationManager.shared.notifyNow(
                title: LanguageManager.shared.s("life.budget.title"),
                body: String(format: LanguageManager.shared.s(key),
                             AppLocale.number(Int(now.spent.rounded())), AppLocale.number(Int(budget.rounded()))))
            return
        }
    }

    /// `withProjects`: My Life also shows the project lists. What comes back mid-pull goes
    /// on screen only once the pull is over (`LoadableStore.whenNotPulling`).
    func load(api: APIClient, withProjects: Bool = false) async {
        if counted == nil, let cached = DiskCache.load(LifeStats.self, key: "life.stats",
                                                       userId: api.currentUserId) {
            counted = cached
        }
        let session = AccountSession.generation
        async let listsCall = withProjects ? try? await api.projectLists() : nil
        let fresh = Outbox.shared.isEmpty ? try? await api.stats() : nil
        let lists = await listsCall
        guard session == AccountSession.generation else { return }
        LoadableStore.whenNotPulling { [self] in
            guard session == AccountSession.generation else { return }
            if let lists, lists != projects { projects = lists }
            guard let fresh else { return }
            countedAt = Date()
            counted = fresh
            localBudget = nil
            DiskCache.save(fresh, key: "life.stats", userId: api.currentUserId)
        }
    }
}

/// Where a tile on top of My Life goes. The tiles sit side by side in one row, so they are
/// buttons that set this and the screen pushes it (`navigationDestination`): four
/// NavigationLinks in one list row are one tap target, and one tap pushed all of them.
enum LifeRoute: Hashable {
    case list(BlockKind)
    case reminders
    case expenses

    @ViewBuilder var destination: some View {
        switch self {
        case .list(let kind): ItemsView(kind: kind)
        case .reminders: SchedulesView()
        case .expenses: LogView(kind: "expense")
        }
    }
}

/// Top of My Life: thirty days as lit squares (how much you logged each day), the month in
/// three numbers, the four places he opens most, then one list of everything else. The log
/// follows under it. Each piece is its own list row (the body is a Group, which a List
/// splits into rows), so a row is one tap target and a change in one does not re-lay the rest.
struct LifeHeader: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    let stats: LifeStats
    let projects: [String]
    /// The day picked on the strip; the log below shows only it.
    @Binding var day: Date?
    /// The tile tapped, pushed by the screen.
    @Binding var route: LifeRoute?
    @Environment(\.dynamicTypeSize) private var typeSize
    /// Opens the spending sheet (presented by the screen, not from inside a list row).
    let openSpending: () -> Void

    private var perDay: [Int] { stats.days }

    var body: some View {
        Group {
            OneTimeTip(tip: LifeDayTip()).blockRow()
            monthStrip.blockRow()
            monthNumbers.blockRow()
            often.blockRow()
            sectionTitle(lang.s("life.everything")).blockRow()
            link(lang.s("life.lists"), "list.bullet", Theme.Kinds.shopping,
                 count: kinds.lists.count + projects.count) {
                ListsIndexView(projects: projects)
            }
            link(lang.s("blocks.reminders"), "bell.fill", Theme.Kinds.reminders) { SchedulesView() }
            link(lang.s("blocks.future"), "envelope.fill", Theme.Kinds.quiet) {
                SchedulesView(kind: "message_to_future_self")
            }
            if state.showsTables || state.showsBoards {
                link(lang.s("life.tablesPages"), "tablecells", Theme.Kinds.money) { TablesIndexView() }
            }
            link(lang.s("life.people"), "person.fill", Theme.Kinds.people) { PeopleView() }
            sectionTitle(lang.s("life.log")).blockRow()
        }
    }

    private func sectionTitle(_ text: String) -> some View {
        Text(text)
            .scaledFont(13, weight: .semibold)
            .foregroundColor(Theme.Colors.tertiaryText)
            .padding(.top, Theme.Spacing.sm)
            .accessibilityAddTraits(.isHeader)
    }

    // MARK: Most used

    private struct Tile: Identifiable {
        let title: String
        let symbol: String
        let color: Color
        let route: LifeRoute
        var id: String { title }
    }

    /// Shopping, reminders, tasks and expenses: the lists among them only if he has them.
    private var tiles: [Tile] {
        var out: [Tile] = []
        if let k = kinds.lists.first(where: { $0.name == "shopping" }) {
            out.append(Tile(title: k.label(lang.lang), symbol: k.icon, color: Theme.Kinds.shopping,
                            route: .list(k)))
        }
        out.append(Tile(title: lang.s("blocks.reminders"), symbol: "bell.fill", color: Theme.Kinds.reminders,
                        route: .reminders))
        if let k = kinds.lists.first(where: { $0.name == "tasks" }) {
            out.append(Tile(title: k.label(lang.lang), symbol: k.icon, color: Theme.Kinds.doing,
                            route: .list(k)))
        }
        out.append(Tile(title: lang.s("life.expenses"), symbol: "creditcard.fill", color: Theme.Kinds.money,
                        route: .expenses))
        return out
    }

    private var often: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            sectionTitle(lang.s("life.often"))
            HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                ForEach(tiles) { tile in
                    Button { route = tile.route } label: {
                        VStack(spacing: 6) {
                            KindIcon(symbol: tile.symbol, color: tile.color,
                                     size: 52 * DisplaySettings.shared.elementScale)
                            Text(tile.title)
                                .font(Theme.Typography.caption)
                                .foregroundColor(Theme.Colors.primaryText)
                                .lineLimit(2)
                                .multilineTextAlignment(.center)
                        }
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    // Borderless: each button in the row takes its own taps.
                    .buttonStyle(.borderless)
                    .accessibilityLabel(tile.title)
                }
            }
        }
    }

    // MARK: Everything

    /// One row, one link: the list draws its own chevron.
    private func link<Destination: View>(_ title: String, _ symbol: String, _ color: Color, count: Int? = nil,
                                         @ViewBuilder to destination: @escaping () -> Destination) -> some View {
        NavigationLink { destination() } label: {
            HStack(spacing: Theme.Spacing.md) {
                KindIcon(symbol: symbol, color: color)
                Text(title)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Spacer(minLength: 0)
                if let count, count > 0 {
                    Text(AppLocale.number(count))
                        .font(Theme.Typography.subheadline.monospacedDigit())
                        .foregroundColor(Theme.Colors.tertiaryText)
                }
            }
            .frame(minHeight: 44)
        }
        .listRowBackground(Theme.Colors.card)
        .listRowSeparatorTint(Theme.Colors.hairline)
        .listRowInsets(EdgeInsets(top: Theme.Spacing.xs, leading: Theme.Spacing.md,
                                  bottom: Theme.Spacing.xs, trailing: Theme.Spacing.md))
    }

    private var monthStrip: some View {
        let counts = perDay
        let top = max(counts.max() ?? 1, 1)
        return VStack(alignment: .leading, spacing: 6) {
            Text(lang.s("life.month"))
                .scaledFont(13, weight: .semibold, design: .rounded)
                .foregroundColor(Theme.Colors.tertiaryText)
            HStack(spacing: 3) {
                ForEach(Array(counts.enumerated()), id: \.offset) { i, n in
                    let date = dayAt(i)
                    let picked = day.map { Calendar.current.isDate($0, inSameDayAs: date) } ?? false
                    RoundedRectangle(cornerRadius: 3)
                        .fill(n == 0 ? Theme.Colors.surface.opacity(0.6)
                              : Theme.Colors.accent.opacity(0.25 + 0.75 * Double(n) / Double(top)))
                        .frame(height: picked ? 30 : 22)
                        .overlay(i == 29 || picked ? RoundedRectangle(cornerRadius: 3)
                            .stroke(picked ? Theme.Colors.accent : Theme.Colors.primaryText.opacity(0.6),
                                    lineWidth: picked ? 2 : 1) : nil)
                        .contentShape(Rectangle())
                        .onTapGesture {
                            Haptics.play(.selection)
                            withAnimation(Animation.spring(response: 0.35).reduced) { day = picked ? nil : date }
                        }
                        .accessibilityElement()
                        .accessibilityLabel(String(format: lang.s("a11y.dayStrip"),
                            date.formatted(Date.FormatStyle(date: .abbreviated, time: .omitted)
                                .locale(AppLocale.current)), AppLocale.number(n)))
                        .accessibilityHint(lang.s("a11y.dayStripHint"))
                        .accessibilityAddTraits(picked ? [.isButton, .isSelected] : .isButton)
                }
            }
            .frame(height: 30)
            if let day {
                HStack(spacing: Theme.Spacing.sm) {
                    Text(day.formatted(Date.FormatStyle(date: .complete, time: .omitted).locale(AppLocale.current)))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.primaryText)
                    Button { withAnimation { self.day = nil } } label: {
                        Image(systemName: "xmark.circle.fill").foregroundColor(Theme.Colors.tertiaryText)
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel(lang.s("life.showAll"))
                }
                .transition(.opacity)
            }
        }
    }

    private func dayAt(_ index: Int) -> Date {
        let cal = Calendar.current
        return cal.date(byAdding: .day, value: index - 29, to: cal.startOfDay(for: Date())) ?? Date()
    }

    /// This month at a glance in one card: spent (tap for the budget), habits kept, things
    /// logged. One under the other at the largest text sizes.
    private var monthNumbers: some View {
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: Theme.Spacing.md))
                                                  : AnyLayout(HStackLayout(alignment: .top, spacing: Theme.Spacing.md))
        return layout {
            Button(action: openSpending) {
                stat(value: AppLocale.number(Int(stats.spent.rounded())), key: "life.stat.spent",
                     progress: budgetShare)
            }
            .buttonStyle(.borderless)
            stat(value: AppLocale.number(stats.habits), key: "life.stat.habits")
            stat(value: AppLocale.number(stats.logged), key: "life.stat.logged")
        }
        .padding(Theme.Spacing.md)
        .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(Theme.Colors.card))
    }

    /// This month's spending against the limit, nil when there is none.
    private var budgetShare: Double? {
        guard let budget = stats.budget, budget > 0 else { return nil }
        return stats.spent / budget
    }

    private func stat(value: String, key: String, progress: Double? = nil) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value)
                .scaledFont(20, weight: .bold, design: .rounded)
                .monospacedDigit()
                .foregroundColor(Theme.Colors.primaryText)
            Text(lang.s(key))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .lineLimit(2)
            if let progress {
                BudgetBar(share: progress).padding(.top, 4)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// His lists and the projects Sandy keeps from chat, a row each.
struct ListsIndexView: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var kinds = KindsStore.shared
    let projects: [String]

    var body: some View {
        List {
            ForEach(kinds.lists) { k in
                NavigationLink { ItemsView(kind: k) } label: {
                    Label { Text(k.label(lang.lang)) } icon: {
                        KindIcon(symbol: k.icon, color: Theme.Kinds.color(k.name))
                    }
                }
            }
            ForEach(projects, id: \.self) { list in
                let name = String(list.dropFirst("project:".count))
                NavigationLink {
                    ItemsView(kind: BlockKind(name: list, block: .list, labels: ["ar": name, "en": name],
                                              icon: "folder.fill", prefix: false))
                } label: {
                    Label { Text(name) } icon: { KindIcon(symbol: "folder.fill", color: Theme.Kinds.quiet) }
                }
            }
        }
        .navigationTitle(lang.s("life.lists"))
    }
}

/// His tables and pages, as cards.
struct TablesIndexView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: Theme.Spacing.sm)],
                      spacing: Theme.Spacing.sm) {
                if state.showsTables { TablesCards() }
                if state.showsBoards { BoardsCards() }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("life.tablesPages"))
    }
}

// MARK: - حالة فاضية حيّة (مشتركة)

/// حالة فاضية ودودة: أفاتار ساندي + سطر تشجيع عربي — بدل أيقونة باهتة.
/// تطفو بنعومة لتعطي إحساس بالحياة.
struct LivelyEmptyState: View {
    let line: String
    var mood: SandyAvatar.Mood = .happy

    @State private var bob = false

    var body: some View {
        VStack(spacing: Theme.Spacing.md) {
            SandyAvatar(size: 64, mood: mood)
                .offset(y: bob ? -6 : 0)
                .animation(Animation.easeInOut(duration: 2.2).repeatForever(autoreverses: true).reduced, value: bob)
            Text(line)
                .font(Theme.Typography.subheadline)
                .foregroundColor(Theme.Colors.secondaryText)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, Theme.Spacing.xl)
        .onAppear { bob = true }
    }
}

// ─────────────────────────────────────────────────────────────────────────
// MARK: - الستورات (مصدر الحقيقة لكل قسم)
//
// كل ستور يملك بياناته + الجلب + التعديلات، مستقل عن دورة حياة الشاشة. الجلب
// بمهمة مملوكة للستور، فإلغاء إيماءة السحب/التنقّل ما يلغيه — والجديد يبيّن دايماً.

/// Spent against the limit: green, amber from 80%, red past it.
struct BudgetBar: View {
    let share: Double

    var body: some View {
        // Scaled, not measured: a GeometryReader in a list row re-lays the row while it
        // scrolls, which shook My Life on pull-to-refresh.
        Capsule()
            .fill(Theme.Colors.surface.opacity(0.8))
            .overlay(alignment: .leading) {
                Capsule()
                    .fill(share >= 1 ? Theme.Colors.danger : share >= 0.8 ? Theme.Colors.warn : Theme.Colors.success)
                    .scaleEffect(x: min(max(share, 0), 1), anchor: .leading)
            }
            .frame(height: 5)
    }
}

/// This month's spending: the limit (set here), and what went where.
struct SpendingSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let stats: LifeStats
    @State private var budget = ""

    private var categories: [(String, Double)] {
        (stats.byCategory ?? [:]).sorted { $0.value > $1.value }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section(lang.s("life.budget.limit")) {
                    TextField(lang.s("life.budget.none"), text: $budget).keyboardType(.decimalPad)
                    if let limit = stats.budget, limit > 0 {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(String(format: lang.s("life.budget.used"),
                                        AppLocale.number(Int(stats.spent.rounded())),
                                        AppLocale.number(Int(limit.rounded()))))
                                .font(Theme.Typography.subheadline)
                            BudgetBar(share: stats.spent / limit)
                        }
                    }
                }
                Section(lang.s("life.budget.where")) {
                    if categories.isEmpty {
                        Text(lang.s("life.budget.empty")).foregroundColor(Theme.Colors.secondaryText)
                    }
                    ForEach(categories, id: \.0) { name, amount in
                        HStack {
                            Label(lang.s("blocks.cat." + name), systemImage: ExpenseCategory.icon(name))
                            Spacer()
                            Text(AppLocale.number(Int(amount.rounded())))
                                .font(Theme.Typography.headline)
                        }
                    }
                }
            }
            .navigationTitle(lang.s("life.stat.spent"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(lang.s("blocks.cancel")) { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("blocks.save")) {
                        let value = Digits.number(budget) ?? 0
                        LifeStatsStore.shared.setBudget(api: state.api, value)
                        dismiss()
                    }
                }
            }
            .onAppear {
                if let limit = stats.budget, limit > 0 { budget = String(Int(limit.rounded())) }
            }
        }
        .presentationDetents([.medium, .large])
    }
}
