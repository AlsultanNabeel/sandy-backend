import SwiftUI

/// «ليش قطعة مش ظاهرة؟» — the server's check (`GET /api/diagnose`) in plain words: each
/// board (connected or not, its version, when it was last heard), parts a board has that
/// the app does not know yet, parts the app knows that no board has announced, and
/// whether the screen was set up.
struct DiagnoseView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var report: DiagnoseReport?
    @State private var failed = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if let report {
                    boards(report)
                    checks(report)
                } else if failed {
                    SandyNotice(lang.s("robot.diag.failed"), kind: .gentleWarning)
                } else {
                    SkeletonList(rows: 3)
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("robot.hub.diagnose"))
        .task { await load() }
        .pullToRefresh { await load() }
    }

    private func load() async {
        do {
            report = try await state.api.diagnose()
            failed = false
        } catch {
            failed = report == nil
        }
    }

    private func boards(_ r: DiagnoseReport) -> some View {
        CardGroup(title: lang.s("robot.diag.boards")) {
            if r.nodes.isEmpty { line("exclamationmark.circle", lang.s("robot.diag.noBoards"), Theme.Colors.warning) }
            ForEach(r.nodes, id: \.nodeId) { n in
                line(n.online == true ? "checkmark" : "exclamationmark.circle",
                     String(format: lang.s(n.online == true ? "robot.diag.online" : "robot.diag.offline"),
                            n.nodeId, n.firmware ?? "?", BlockDate.text(n.lastSeen) ?? "—"),
                     n.online == true ? Theme.Colors.ice : Theme.Colors.warning)
            }
        }
    }

    private func checks(_ r: DiagnoseReport) -> some View {
        let c = r.checks
        return CardGroup(title: lang.s("robot.diag.parts")) {
            if c.declaredButNoCatalogueEntry.isEmpty && c.catalogueHasButBoardNeverDeclared.isEmpty {
                line("checkmark", lang.s("robot.diag.allKnown"), Theme.Colors.ice)
            }
            if !c.declaredButNoCatalogueEntry.isEmpty {
                line("questionmark.circle",
                     String(format: lang.s("robot.diag.unknownParts"),
                            c.declaredButNoCatalogueEntry.joined(separator: lang.s("common.listSeparator"))),
                     Theme.Colors.warning)
            }
            if !c.catalogueHasButBoardNeverDeclared.isEmpty {
                line("minus.circle",
                     String(format: lang.s("robot.diag.missingParts"),
                            c.catalogueHasButBoardNeverDeclared.joined(separator: lang.s("common.listSeparator"))),
                     Theme.Colors.quiet)
            }
            line(c.screenDeviceExists ? "checkmark" : "exclamationmark.circle",
                 lang.s(c.screenDeviceExists ? "robot.diag.screenOk" : "robot.diag.screenMissing"),
                 c.screenDeviceExists ? Theme.Colors.ice : Theme.Colors.warning)
        }
    }

    private func line(_ icon: String, _ text: String, _ color: Color) -> some View {
        HStack(alignment: .top, spacing: Theme.Spacing.gap) {
            Image(systemName: icon).symbol(Theme.Icon.md).foregroundColor(color).frame(width: SandyCardLine.icon)
                .accessibilityHidden(true)
            Text(text)
                .foregroundColor(Theme.Colors.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, Theme.Spacing.gap)
        .accessibilityElement(children: .combine)
    }
}

/// What `GET /api/diagnose` answers (the parts this screen reads).
struct DiagnoseReport: Decodable {
    struct Node: Decodable {
        let nodeId: String
        let online: Bool?
        let firmware: String?
        let lastSeen: String?

        enum CodingKeys: String, CodingKey {
            case online, firmware
            case nodeId = "node_id"
            case lastSeen = "last_seen"
        }
    }

    struct Checks: Decodable {
        let declaredButNoCatalogueEntry: [String]
        let catalogueHasButBoardNeverDeclared: [String]
        let screenDeviceExists: Bool

        enum CodingKeys: String, CodingKey {
            case declaredButNoCatalogueEntry = "declared_but_no_catalogue_entry"
            case catalogueHasButBoardNeverDeclared = "catalogue_has_but_board_never_declared"
            case screenDeviceExists = "screen_device_exists"
        }
    }

    let nodes: [Node]
    let checks: Checks
}

extension APIClient {
    func diagnose() async throws -> DiagnoseReport {
        try await fetch("/api/diagnose")
    }
}
