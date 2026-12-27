import SwiftUI

/// My Life: his things as cards (lists, spending, people, tables and pages, photos), then what
/// happened, day by day, with search, filters and a summary when asked.
struct LifeView: View {
    var body: some View { LogView(isLife: true) }
}

/// The built-in page `life` (`UI_CUSTOMIZATION.md`): any feature, device, part of another page
/// or page of his that he put on My Life, in his order and sizes, above its cards and its log.
/// The log stays one list: its search and filters are over the whole of it (`UI_CUSTOMIZATION.md`
/// 7.3). Devices are read only when one is on the page.
struct LifePageCanvas: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var page = LayoutStore.shared.model("life")
    @StateObject private var editor = PageEditor(pageID: "life")
    @StateObject private var devices = DevicesStore()
    @State private var openDevice: DeviceItem?
    @State private var editingDevice: DeviceItem?

    private var hasDevices: Bool { page.page.components.contains { $0.kind == .device } || editor.isEditing }

    var body: some View {
        PageCanvas(model: page, editor: editor, devices: devices, family: "life",
                   part: { _ in EmptyView() },
                   openDevice: { openDevice = $0 }, editDevice: { editingDevice = $0 })
            .task(id: hasDevices) {
                if hasDevices { await devices.load(api: state.api) }
            }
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

/// My Life's numbers from the server (the whole log), kept on disk, plus what was made
/// on the phone since they were counted.
@MainActor
final class LifeStatsStore: ObservableObject {
    static let shared = LifeStatsStore()
    @Published private var counted: LifeStats?
    private var countedAt = Date.distantPast
    /// Set on the phone and not counted by the server yet.
    @Published private var localBudget: Double?
    @Published private var localCurrency: String?
    /// The lists Sandy keeps from chat («project:<name>»), read with My Life's numbers.
    @Published private(set) var projects: [String] = []

    var stats: LifeStats {
        var out = (counted ?? LifeStats(spent: 0, byCategory: [:], budget: 0))
            .including(LogStore.madeSince(countedAt))
        if let localBudget { out.budget = localBudget }
        if let localCurrency { out.currency = localCurrency }
        return out
    }

    /// Signed out: the next account starts from nothing, not from these numbers.
    func reset() {
        counted = nil
        countedAt = .distantPast
        localBudget = nil
        localCurrency = nil
        projects = []
    }

    func setBudget(api: APIClient, _ amount: Double) {
        localBudget = amount
        Task { try? await api.setBudget(amount) }
    }

    func noteCurrency(_ code: String) { localCurrency = code }

    func setCurrency(api: APIClient, _ code: String) {
        noteCurrency(code)
        Task { try? await api.setCurrency(code) }
    }

    /// The first currency an expense is added in is his own from then on, on the server as here.
    func firstCurrency(_ code: String) {
        if stats.currency?.isEmpty == true { localCurrency = code }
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
            localCurrency = nil
            DiskCache.save(fresh, key: "life.stats", userId: api.currentUserId)
        }
    }
}

/// Where a card on top of My Life goes. The cards are list rows with buttons in them, so a
/// button sets this and the screen pushes it (`navigationDestination`): several
/// NavigationLinks in one list row are one tap target, and one tap pushed all of them.
enum LifeRoute: Hashable {
    case list(BlockKind)
    case reminders
    case future
    case expenses
    case people
    case tables
    case table(String)
    case board(String)
    case photos

    @ViewBuilder var destination: some View {
        switch self {
        case .list(let kind): ItemsView(kind: kind)
        case .reminders: SchedulesView()
        case .future: SchedulesView(kind: "message_to_future_self")
        case .expenses: LogView(kind: "expense")
        case .people: PeopleView()
        case .tables: TablesIndexView()
        case .table(let id): OpenTable(tableID: id)
        case .board(let id): BoardView(boardID: id)
        case .photos: PhotosView()
        }
    }
}

/// One table opened by name from a card: its own store, the table list read first so the
/// screen knows its fields.
private struct OpenTable: View {
    @EnvironmentObject var state: AppState
    @StateObject private var store = TablesStore()
    let tableID: String

    var body: some View {
        TableView(store: store, tableID: tableID)
            .task { await store.load(api: state.api) }
    }
}

/// His tables and pages, as cards.
struct TablesIndexView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var boards = BoardsStore()

    var body: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: Theme.Spacing.sm)],
                      spacing: Theme.Spacing.sm) {
                if state.showsTables { TablesCards() }
                if state.showsBoards { BoardsCards(store: boards) }
            }
            .padding([.horizontal, .top], Theme.Spacing.lg)
            DeletedPagesRow().padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .modifier(BoardsFollow(store: boards))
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

/// What opens the month's spending as a bubble.
struct SpendingOpen: Identifiable {
    var id: Int { 0 }
}

/// This month's spending as a bubble: the number, the limit (set here), and what went where,
/// each category with its share.
struct SpendingCard: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject private var life = LifeStatsStore.shared
    let dismiss: () -> Void
    @State private var budget = ""

    private var stats: LifeStats { life.stats }

    private var categories: [(String, Double)] {
        (stats.byCategory ?? [:]).filter { $0.value > 0 }.sorted { $0.value > $1.value }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(lang.s("life.stat.spent"))
                    .scaledFont(13, weight: .semibold, design: .rounded)
                    .foregroundColor(Theme.Colors.tertiaryText)
                Text(AppLocale.number(Int(stats.spent.rounded())))
                    .scaledFont(34, weight: .bold, design: .rounded, relativeTo: .largeTitle)
                    .monospacedDigit()
                    .foregroundColor(Theme.Colors.primaryText)
                    .contentTransition(.numericText(value: stats.spent))
                if let limit = stats.budget, limit > 0 {
                    Text(String(format: lang.s("life.budget.used"), AppLocale.number(Int(stats.spent.rounded())),
                                AppLocale.number(Int(limit.rounded()))))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                    BudgetBar(share: stats.spent / limit)
                }
            }
            SheetSection(title: lang.s("life.budget.where")) {
                if categories.isEmpty {
                    Text(lang.s("life.budget.empty"))
                        .font(Theme.Typography.subheadline)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                ForEach(categories, id: \.0) { name, amount in
                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Label(lang.s("blocks.cat." + name), systemImage: ExpenseCategory.icon(name))
                                .font(Theme.Typography.body)
                                .foregroundColor(Theme.Colors.primaryText)
                            Spacer()
                            Text(AppLocale.number(Int(amount.rounded())))
                                .font(Theme.Typography.headline.monospacedDigit())
                                .foregroundColor(Theme.Colors.primaryText)
                        }
                        Capsule()
                            .fill(Theme.Colors.surface)
                            .overlay(alignment: .leading) {
                                Capsule().fill(Theme.Kinds.money)
                                    .scaleEffect(x: stats.spent > 0 ? amount / stats.spent : 0, anchor: .leading)
                            }
                            .frame(height: 4)
                            .accessibilityHidden(true)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            SheetSection(title: lang.s("life.budget.limit")) {
                TextField(lang.s("life.budget.none"), text: $budget)
                    .keyboardType(.decimalPad)
                    .sheetField()
            }
            BubbleActions(title: lang.s("blocks.save"), cancel: dismiss) {
                LifeStatsStore.shared.setBudget(api: state.api, Digits.number(budget) ?? 0)
                Haptics.play(.success)
                dismiss()
            }
        }
        .onAppear {
            if let limit = stats.budget, limit > 0 { budget = String(Int(limit.rounded())) }
        }
    }
}
