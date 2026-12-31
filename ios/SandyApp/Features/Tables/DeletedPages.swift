import SwiftUI

/// A table or a page he deleted that can still come back: what it holds, and the day it goes
/// for good.
struct DeletedPage: Identifiable, Hashable {
    let id: String
    let isTable: Bool
    let name: String
    /// A table's rows, a page's pieces.
    let count: Int
    var icon: String?
    let until: String

    /// Whole days left, one at least: it is still here.
    func daysLeft(now: Date = Date()) -> Int {
        guard let end = NotificationManager.parseISO(until) else { return 1 }
        return Swift.max(1, Int((end.timeIntervalSince(now) / 86_400).rounded(.up)))
    }
}

/// His deleted tables and pages, each brought back with one button (`/api/tables/deleted`,
/// `/api/boards/deleted`).
@MainActor
final class DeletedPagesStore: LoadableStore {
    @Published private(set) var pages: [DeletedPage] = [] { didSet { noteEdit() } }
    @Published private(set) var returning: Set<String> = []

    func load(tables: Bool, boards: Bool, api: APIClient) async {
        let gen = beginLoad()
        defer { endLoad(gen) }
        clearNotice()
        let edits = localEdits
        do {
            async let t = tables ? api.deletedTables() : []
            async let b = boards ? api.deletedBoards() : []
            let found = try await t + b
            // One brought back while this was on its way is not shown again.
            guard isCurrentLoad(gen), edits == localEdits else { return }
            // Each list comes newest first; both together, the one with longest left leads.
            applyLoad { pages = found.sorted { $0.until > $1.until } }
            markLoaded()
        } catch {
            failLoad(error, generation: gen) { notify("tables.deleted.loadFailed") }
        }
    }

    /// Back in its place; true when it is. Refused (its name was taken since), it stays with why.
    func bringBack(_ page: DeletedPage, api: APIClient) async -> Bool {
        guard !returning.contains(page.id) else { return false }
        returning.insert(page.id)
        defer { returning.remove(page.id) }
        clearNotice()
        do {
            if page.isTable {
                try await api.undeleteTable(id: page.id)
            } else {
                try await api.undeleteBoard(id: page.id)
            }
            pages.removeAll { $0.id == page.id }
            let changed: Notification.Name = page.isTable ? .sandyTablesChanged : .sandyBoardsChanged
            NotificationCenter.default.post(name: changed, object: nil)
            return true
        } catch let error as APIError {
            if error.code == "gone_for_good" { pages.removeAll { $0.id == page.id } }
            notice = error.message
        } catch {
            notify("tables.deleted.failed")
        }
        return false
    }
}

/// The way in, under his tables and pages: always there, so what he deletes has a place he knows.
struct DeletedPagesRow: View {
    @EnvironmentObject var lang: LanguageManager

    var body: some View {
        SandyCard {
            NavigationLink { DeletedPagesView() } label: {
                SandyRow(icon: "trash", title: lang.s("tables.deleted"), value: nil)
            }
            .buttonStyle(.row)
        }
    }
}

struct DeletedPagesView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = DeletedPagesStore()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.gap) {
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                }
                if !store.pages.isEmpty {
                    QuietNote(lang.s("tables.deleted.note"))
                    SandyCard { ForEach(store.pages) { row($0) } }
                } else if store.loading {
                    LoadingDots().frame(maxWidth: .infinity).padding(.top, Theme.Spacing.xl)
                } else if store.notice.isEmpty {
                    EmptyStage(line: lang.s("tables.deleted.empty"))
                }
            }
            .padding(Theme.Spacing.lg)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: store.pages)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("tables.deleted"))
        .task { await load() }
        .pullToRefresh { await load() }
    }

    private func row(_ page: DeletedPage) -> some View {
        SandyRow(icon: page.isTable ? "tablecells" : page.icon ?? "rectangle.grid.1x2",
                 title: page.name, detail: detail(page)) {
            Button(lang.s("tables.deleted.back")) {
                Task {
                    if await store.bringBack(page, api: state.api) {
                        Haptics.play(.success)
                        NoticeCenter.shared.post(String(format: lang.s("tables.deleted.done"), page.name))
                    }
                }
            }
            .buttonStyle(.sandy(.link, wide: false))
            .disabled(store.returning.contains(page.id))
        }
    }

    private func detail(_ page: DeletedPage) -> String {
        let holds = lang.n(page.isTable ? "tables.rows" : "boards.pieces", page.count)
        let days = lang.n("tables.deleted.days", page.daysLeft())
        return holds + " · " + String(format: lang.s("tables.deleted.left"), days)
    }

    private func load() async {
        await store.load(tables: state.showsTables, boards: state.showsBoards, api: state.api)
    }
}
