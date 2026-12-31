import AuthenticationServices
import SwiftUI

/// The outside services, from Profile: his, then a list to pick from by group or search, each
/// connected with a tap and his own sign-in on the service's page, and «+» for any other by its address. She reads from them
/// at once and changes or sends nothing without his yes.
struct ConnectionsView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.webAuthenticationSession) private var webSignIn
    @Environment(\.openURL) private var openURL
    @StateObject private var store = ConnectionsStore()
    @State private var adding = false
    @State private var removing: Ask?
    @State private var search = ""

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if search.isEmpty { his }
            let list = store.list(matching: search)
            ForEach(list) { group in
                SandySection(group.name) { CardRows(group.services, icons: false) { listed($0) } }
            }
            if list.isEmpty, !search.isEmpty {
                EmptyStage(line: lang.s("connections.none"))
            }
        }
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s("connections.search"))
        .overlay { if store.loading && store.groups.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("connections.title"))
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { adding = true } label: { Image(systemName: "plus").cornerButton() }
                    .accessibilityLabel(lang.s("connections.add"))
            }
        }
        .sheet(isPresented: $adding) {
            AddServiceSheet(store: store, connect: connect)
                .environmentObject(lang)
        }
        .smallSheet(item: $removing) { ask, close in
            ConfirmCard(title: lang.s("connections.removeAsk"), note: lang.s("connections.removeNote"),
                        action: lang.s("connections.remove"), dismiss: close) {
                guard let service = store.services.first(where: { $0.key == ask.id }) else { return }
                Task { await store.remove(service, api: state.api) }
            }
        }
        .task { await store.load(api: state.api) }
        .pullToRefresh { await store.load(api: state.api) }
    }

    /// What she offered him on a call, then the ones he connected.
    @ViewBuilder
    private var his: some View {
        if !store.offers.isEmpty {
            SandySection(lang.s("connections.offered")) {
                CardRows(store.offers, icons: false) { service in
                    listed(service)
                        .swipeActions(edge: .trailing) { dismissButton(service) }
                        .contextMenu { dismissButton(service) }
                }
            }
        }
        if !store.services.isEmpty {
            SandySection(lang.s("connections.mine")) { CardRows(store.services) { row($0) } }
        }
        QuietNote(lang.s("connections.footer"))
    }

    private func dismissButton(_ service: ListedService) -> some View {
        Button(lang.s("connections.dismiss")) { Task { await store.dismiss(service, api: state.api) } }
    }

    /// One of the list: its name, what she does with it, and the tap that connects it.
    private func listed(_ service: ListedService) -> some View {
        SandyRow(title: service.name, detail: service.line, dimmed: !service.isReady) {
            if store.busy == service.key {
                LoadingDots()
            } else if service.isReady {
                connectButton(service.key, "connections.connect", of: service.name)
            } else {
                RowValue(text: lang.s("connections.notReady"))
            }
        }
    }

    private func connectButton(_ key: String, _ title: String, of name: String) -> some View {
        Button(lang.s(title)) { Task { await connect(key) } }
            .buttonStyle(.sandy(.link, wide: false))
            .disabled(store.busy != nil)
            .accessibilityLabel(lang.s(title) + lang.s("common.listSeparator") + name)
    }

    private func row(_ service: ConnectedService) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            SandyRow(icon: "link", title: service.name, detail: lang.s("connections.status." + service.status),
                     warns: service.status != ConnectedService.on) { action(for: service) }
            if let page = service.manageURL {
                Button(lang.s("connections.manage")) { openURL(page) }
                    .buttonStyle(.sandy(.link, wide: false))
            }
        }
        .swipeActions(edge: .trailing) {
            Button(lang.s("connections.remove"), role: .destructive) { removing = Ask(id: service.key) }
                .tint(Theme.Colors.deep)
        }
    }

    /// Disconnect, or sign in again.
    @ViewBuilder
    private func action(for service: ConnectedService) -> some View {
        if store.busy == service.key {
            LoadingDots()
        } else if service.status == ConnectedService.on {
            Button(lang.s("connections.remove")) { removing = Ask(id: service.key) }
                .buttonStyle(.sandy(.link, wide: false))
        } else {
            connectButton(service.key, "connections.again", of: service.name)
        }
    }

    /// The service's own page, in the system's sign-in window: Sandy never sees his password.
    @discardableResult
    private func connect(_ service: String) async -> Bool {
        let done = await store.connect(service, api: state.api) { page in
            try await webSignIn.authenticate(using: page, callbackURLScheme: "sandy")
        }
        if done { Haptics.play(.success) }
        if done, let page = store.next { openURL(page) }
        return done
    }
}

/// Any other service, by the address it gives for assistants.
private struct AddServiceSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: ConnectionsStore
    let connect: (String) async -> Bool
    @State private var typed = ""

    private var address: String { typed.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        SandySheet(title: lang.s("connections.add"),
                   action: SheetAction(title: lang.s("connections.connect"), enabled: !address.isEmpty,
                                       busy: store.busy != nil, run: add)) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                TextField("", text: $typed, prompt: Text(verbatim: "https://example.com/mcp"))
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .onSubmit(add)
                    .sandyField()
                    .environment(\.layoutDirection, .leftToRight)
                    .accessibilityLabel(lang.s("connections.address"))
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                }
                QuietNote(lang.s("connections.addNote"))
            }
        }
    }

    private func add() {
        guard !address.isEmpty else { return }
        Task { if await connect(address) { dismiss() } }
    }
}
