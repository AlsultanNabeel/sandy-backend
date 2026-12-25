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
    @State private var removing: BubbleAsk?
    @State private var search = ""

    var body: some View {
        List {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning).listRowBackground(Color.clear)
            }
            if search.isEmpty { his }
            let list = store.list(matching: search)
            ForEach(list) { group in
                Section(group.name) { ForEach(group.services) { listed($0) } }
            }
            if list.isEmpty, !search.isEmpty {
                Text(lang.s("connections.none"))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .listRowBackground(Color.clear)
            }
        }
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s("connections.search"))
        .overlay { if store.loading && store.groups.isEmpty { ProgressView() } }
        .navigationTitle(lang.s("connections.title"))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { adding = true } label: { Label(lang.s("connections.add"), systemImage: "plus") }
            }
        }
        .sheet(isPresented: $adding) {
            AddServiceSheet(store: store, connect: connect)
                .environmentObject(lang)
        }
        .bubble(item: $removing) { ask, close in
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
            Section(lang.s("connections.offered")) {
                ForEach(store.offers) { service in
                    listed(service)
                        .swipeActions(edge: .trailing) { dismissButton(service) }
                        .contextMenu { dismissButton(service) }
                }
            }
        }
        Section {
            ForEach(store.services) { row($0) }
        } header: {
            if !store.services.isEmpty { Text(lang.s("connections.mine")) }
        } footer: {
            Text(lang.s("connections.footer"))
        }
    }

    private func dismissButton(_ service: ListedService) -> some View {
        Button(lang.s("connections.dismiss")) { Task { await store.dismiss(service, api: state.api) } }
    }

    /// One of the list: its name, what she does with it, and the tap that connects it.
    private func listed(_ service: ListedService) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(service.name)
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Text(service.line)
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: Theme.Spacing.sm)
            if store.busy == service.key {
                ProgressView()
            } else if service.isReady {
                connectButton(service.key, "connections.connect", of: service.name)
            } else {
                Text(lang.s("connections.notReady"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
        }
    }

    private func connectButton(_ key: String, _ title: String, of name: String) -> some View {
        Button(lang.s(title)) { Task { await connect(key) } }
            .foregroundColor(Theme.Colors.accent)
            .buttonStyle(.borderless)
            .disabled(store.busy != nil)
            .accessibilityLabel(lang.s(title) + lang.s("common.listSeparator") + name)
    }

    private func row(_ service: ConnectedService) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text(service.name)
                        .font(Theme.Typography.body)
                        .foregroundColor(Theme.Colors.primaryText)
                    Text(lang.s("connections.status." + service.status))
                        .font(Theme.Typography.caption)
                        .foregroundColor(Theme.Colors.secondaryText)
                }
                .accessibilityElement(children: .combine)
                Spacer(minLength: Theme.Spacing.sm)
                action(for: service)
            }
            if let page = service.manageURL {
                Button(lang.s("connections.manage")) { openURL(page) }
                    .font(Theme.Typography.subheadline)
                    .foregroundColor(Theme.Colors.accent)
                    .buttonStyle(.borderless)
            }
        }
        .swipeActions(edge: .trailing) {
            Button(lang.s("connections.remove"), role: .destructive) { removing = BubbleAsk(id: service.key) }
        }
    }

    /// Disconnect, or sign in again; his own whose sign-in ended is added again by its address.
    @ViewBuilder
    private func action(for service: ConnectedService) -> some View {
        if store.busy == service.key {
            ProgressView()
        } else if service.status == ConnectedService.on {
            Button(lang.s("connections.remove")) { removing = BubbleAsk(id: service.key) }
                .foregroundColor(Theme.Colors.danger)
                .buttonStyle(.borderless)
        } else if !service.own {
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
                    .sheetField()
                    .environment(\.layoutDirection, .leftToRight)
                    .accessibilityLabel(lang.s("connections.address"))
                if !store.notice.isEmpty {
                    SandyNotice(store.notice, kind: .gentleWarning)
                }
                Text(lang.s("connections.addNote"))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func add() {
        guard !address.isEmpty else { return }
        Task { if await connect(address) { dismiss() } }
    }
}
