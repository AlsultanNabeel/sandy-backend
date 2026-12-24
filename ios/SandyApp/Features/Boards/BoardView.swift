import SwiftUI

/// His pages in «حياتي», under his tables: a card each (its icon and title). There is no card for
/// a new one: a page is made by talking to Sandy.
struct BoardsCards: View {
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: BoardsStore

    var body: some View {
        ForEach(store.boards) { b in
            NavigationLink { BoardView(boardID: b.id) } label: {
                TableCard(icon: b.icon ?? "rectangle.grid.1x2", title: b.title,
                          detail: lang.n("boards.pieces", b.pieces))
            }
            .buttonStyle(.plain)
        }
    }
}

/// Reads his pages for `BoardsCards`, on the screen that shows them: with no page yet the cards
/// are nothing at all, and a load hung on them never ran.
struct BoardsFollow: ViewModifier {
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: BoardsStore

    func body(content: Content) -> some View {
        if state.showsBoards { follow(content) } else { content }
    }

    private func follow(_ content: Content) -> some View {
        content
        .task { await store.load(api: state.api) }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .sandyBoardsChanged)) { _ in
            Task { await store.load(api: state.api) }
        }
        .onChange(of: phase) { _, now in
            if now == .active { Task { await store.load(api: state.api) } }
        }
    }
}

/// One page: its pieces in order. Changed by talk; here only its name, its order, a piece taken
/// off, a step back to a version and its delete, each a new version with its «undo».
struct BoardView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @StateObject private var store = BoardsStore()
    let boardID: String
    @State private var renaming: BubbleAsk?
    @State private var arranging = false
    @State private var versions = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                if !store.notice.isEmpty {
                    Text(verbatim: store.notice).font(Theme.Typography.callout)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                if store.offline {
                    Label(lang.s("boards.offline"), systemImage: "wifi.slash")
                        .font(Theme.Typography.caption).foregroundColor(Theme.Colors.warn)
                }
                if let board = store.board {
                    BoardPieces(board: board, canPress: !store.offline, pressing: store.pressing) { piece, row in
                        Task { await store.press(piece: piece, row: row, api: state.api) }
                    }
                } else if store.loading {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
            .padding()
        }
        .navigationTitle(store.board?.title ?? "")
        .toolbar { ToolbarItem(placement: .navigationBarTrailing) { menu } }
        .task { await store.open(boardID, api: state.api) }
        .pullToRefresh { await store.refresh(api: state.api, quiet: false) }
        .modifier(BoardFollow(store: store))
        .confirmationDialog(store.question?.text ?? "", isPresented: Binding(
            get: { store.question != nil }, set: { if !$0 && store.question != nil { answer(false) } }),
                            titleVisibility: .visible) {
            Button(lang.s("boards.yes")) { answer(true) }
            Button(lang.s("boards.no"), role: .cancel) { answer(false) }
        }
        .bubble(item: $renaming) { _, close in
            RenameCard(heading: lang.s("boards.rename"), placeholder: lang.s("boards.name"),
                       current: store.board?.title ?? "", dismiss: close) { name in
                Task { await store.change(BoardChange(title: name), api: state.api) }
            }
        }
        .sheet(isPresented: $arranging) {
            if let board = store.board {
                BoardArrangeSheet(board: board) { change in
                    Task { await store.change(change, api: state.api) }
                }
                .environmentObject(lang)
            }
        }
        .sheet(isPresented: $versions) {
            BoardVersionsSheet(store: store, boardID: boardID).environmentObject(lang).environmentObject(state)
        }
    }

    private func answer(_ yes: Bool) {
        Task { await store.answer(yes, api: state.api) }
    }

    private var menu: some View {
        Menu {
            Button { renaming = BubbleAsk(id: boardID) } label: {
                Label(lang.s("boards.rename"), systemImage: "pencil")
            }
            Button { arranging = true } label: { Label(lang.s("boards.arrange"), systemImage: "arrow.up.arrow.down") }
            Button { versions = true } label: {
                Label(lang.s("boards.versions"), systemImage: "clock.arrow.circlepath")
            }
            // At once: the server keeps the page and offers «تراجع» (`BoardsStore.delete`).
            Button(role: .destructive) {
                Task { if await store.delete(boardID, api: state.api) { dismiss() } }
            } label: {
                Label(lang.s("boards.delete"), systemImage: "trash")
            }
        } label: {
            Image(systemName: "ellipsis.circle")
        }
        .disabled(store.board == nil || store.offline)
        .accessibilityLabel(lang.s("boards.options"))
    }
}

/// A page's pieces, or «update the app» when its description is newer than this app knows.
struct BoardPieces: View {
    @EnvironmentObject var lang: LanguageManager
    let board: SandyBoard
    var canPress = true
    var pressing: Set<String> = []
    var press: (String, String?) -> Void = { _, _ in }

    var body: some View {
        if (board.schema ?? SandyBoard.knownSchema) > SandyBoard.knownSchema {
            Text(verbatim: lang.s("boards.updatePage"))
                .foregroundColor(Theme.Colors.secondaryText)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Theme.Spacing.md)
                .cardSurface(cornerRadius: Theme.Radius.card)
        } else {
            ForEach(board.pieces) { piece in
                PieceView(piece: piece, canPress: canPress, pressing: pressing.contains(piece.id)) { row in
                    press(piece.id, row)
                }
            }
        }
    }
}

/// A change made anywhere else shows on the open page: after a chat turn or a call
/// (`sandyBlocksChanged`), on the server's `{"sync": "tables"}` and `{"sync": "boards"}`, back
/// in the front, and every `every` while it is open. Each ask carries the page's stamp, so an
/// unchanged page is a 304 and costs the server two fields read.
struct BoardFollow: ViewModifier {
    static let every: Duration = .seconds(20)
    @EnvironmentObject var state: AppState
    @Environment(\.scenePhase) private var phase
    @ObservedObject var store: BoardsStore

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .sandyBlocksChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyTablesChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sandyBoardsChanged)) { _ in
                Task { await store.refresh(api: state.api) }
            }
            .onChange(of: phase) { _, now in
                if now == .active { Task { await store.refresh(api: state.api) } }
            }
            .task {
                while !Task.isCancelled {
                    try? await Task.sleep(for: Self.every)
                    if Task.isCancelled { break }
                    if phase == .active { await store.refresh(api: state.api) }
                }
            }
    }
}

/// The pieces in a list to drag into order or take off; saved as one new version.
private struct BoardArrangeSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    let board: SandyBoard
    let save: (BoardChange) -> Void
    @State private var pieces: [BoardPiece] = []

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(pieces) { p in
                        Text(verbatim: BoardArrangeSheet.name(p, lang))
                    }
                    .onMove { pieces.move(fromOffsets: $0, toOffset: $1) }
                    .onDelete { pieces.remove(atOffsets: $0) }
                } footer: { Text(lang.s("boards.arrangeHint")) }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle(lang.s("boards.arrange"))
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(lang.s("common.cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(lang.s("boards.save")) {
                        let kept = Set(pieces.map(\.id))
                        let drop = board.pieces.map(\.id).filter { !kept.contains($0) }
                        save(BoardChange(order: pieces.map(\.id), drop: drop.isEmpty ? nil : drop))
                        dismiss()
                    }
                    .disabled(pieces.map(\.id) == board.pieces.map(\.id))
                }
            }
            .onAppear { pieces = board.pieces }
        }
    }

    /// A piece as the list names it: its title, its words, its button's label, or its kind.
    @MainActor
    static func name(_ p: BoardPiece, _ lang: LanguageManager) -> String {
        let kind = lang.s("boards.kind." + p.type.rawValue)
        let own = [p.title, p.text, p.label].compactMap { $0 }.first { !$0.isEmpty }
        return own.map { "\(kind) · \($0)" } ?? kind
    }
}

/// The versions kept of a page, newest first; one opens read only with today's data, and a step
/// back to it is a new version (asked first).
private struct BoardVersionsSheet: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: BoardsStore
    let boardID: String
    @State private var kept: [BoardVersion] = []
    @State private var failed = false

    var body: some View {
        NavigationStack {
            List(kept) { v in
                NavigationLink {
                    BoardVersionView(store: store, boardID: boardID, version: v.version,
                                     current: v.version == store.board?.version) { dismiss() }
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(String(format: lang.s("boards.version"), AppLocale.number(v.version)))
                            .font(Theme.Typography.callout.weight(.semibold))
                        Text(verbatim: [reason(v), BoardTime.shown(v.at)].compactMap { $0 }.joined(separator: " · "))
                            .font(Theme.Typography.caption).foregroundColor(Theme.Colors.secondaryText)
                    }
                }
            }
            .overlay { if failed { SandyNotice(lang.s("boards.versionsFailed"), kind: .gentleWarning).padding() } }
            .navigationTitle(lang.s("boards.versions"))
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(lang.s("common.done")) { dismiss() } } }
            .task {
                do {
                    kept = try await state.api.boardVersions(id: boardID)
                    failed = false
                } catch {
                    failed = !error.isCancellation
                }
            }
        }
    }

    private func reason(_ v: BoardVersion) -> String? {
        switch v.reason {
        case "restore": return String(format: lang.s("boards.reason.restore"), AppLocale.number(v.restoredFrom ?? 0))
        case "new", "edit", "screen": return lang.s("boards.reason." + (v.reason ?? ""))
        default: return nil
        }
    }
}

/// An older version as it would look today, its buttons off; «go back to this version».
private struct BoardVersionView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @ObservedObject var store: BoardsStore
    let boardID: String
    let version: Int
    let current: Bool
    let done: () -> Void
    @State private var board: SandyBoard?
    @State private var failed = false
    @State private var asking = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                if current {
                    Text(lang.s("boards.current"))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                if let board {
                    BoardPieces(board: board, canPress: false)
                } else if failed {
                    SandyNotice(lang.s("boards.loadFailed"), kind: .gentleWarning)
                } else {
                    ProgressView()
                }
            }
            .padding()
        }
        .navigationTitle(String(format: lang.s("boards.version"), AppLocale.number(version)))
        .toolbar {
            if !current {
                ToolbarItem(placement: .confirmationAction) { Button(lang.s("boards.restore")) { asking = true } }
            }
        }
        .task {
            do {
                board = try await state.api.boardVersion(id: boardID, version: version)
                failed = false
            } catch {
                failed = !error.isCancellation
            }
        }
        .confirmationDialog(lang.s("boards.restoreAsk"), isPresented: $asking, titleVisibility: .visible) {
            Button(lang.s("boards.restore")) {
                Task {
                    await store.restore(to: version, api: state.api)
                    done()
                }
            }
        }
    }
}
