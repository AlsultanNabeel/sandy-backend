import SwiftUI

/// «كل إشي بعمله»: all she can do, by what it is for, each with how to ask for it in his own words
/// and the way to its page. It is reached from Today, and it is the first thing for someone who
/// does not know what to ask.
struct EverythingView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @State private var search = ""
    @State private var shown: Ability?
    @State private var page: Ability?

    private var query: String { search.trimmingCharacters(in: .whitespaces) }

    /// What this account has, narrowed by the search.
    private var groups: [(key: String, abilities: [Ability])] {
        Ability.groups.map { group in
            (group.key, group.abilities.filter { ability in
                ability.isOn(state) && (query.isEmpty || LifeFound.matches(ability.name(lang), query)
                                        || LifeFound.matches(ability.words(lang), query))
            })
        }
        .filter { !$0.abilities.isEmpty }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if groups.isEmpty { EmptyStage(line: lang.s("chat.searchEmpty"), mood: "curious") }
                ForEach(groups, id: \.key) { group in
                    CardGroup(title: lang.s("everything.group." + group.key)) {
                        ForEach(group.abilities) { ability in
                            Button { shown = ability } label: {
                                SandyRow(icon: ability.icon, title: ability.name(lang))
                            }
                        }
                    }
                    .buttonStyle(.row)
                }
            }
            .padding(Theme.Spacing.lg)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(SandyBackground())
        .navigationTitle(lang.s("everything.title"))
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: lang.s("everything.search"))
        .navigationDestination(item: $page) { $0.page }
        .smallSheet(item: $shown) { ability, close in
            VStack(alignment: .leading, spacing: Theme.Spacing.md) {
                SheetTitle(ability.name(lang))
                Text(String(format: lang.s("everything.say"), ability.words(lang)))
                    .foregroundColor(Theme.Colors.quiet)
                    .fixedSize(horizontal: false, vertical: true)
                SandyButton(title: lang.s("everything.try")) {
                    close()
                    ChatPrefill.shared.open(ability.words(lang))
                }
                if ability.hasPage {
                    SandyButton(title: lang.s("everything.open"), weight: .second) {
                        close()
                        page = ability
                    }
                }
            }
        }
    }
}

/// One thing she can do. Its name and the words that ask for it are `everything.<id>` and
/// `everything.<id>.say`.
struct Ability: Identifiable, Hashable {
    let id: String
    let icon: String
    /// It has a page of its own; the rest is only asked for.
    var hasPage = true

    static let groups: [(key: String, abilities: [Ability])] = [
        ("day", [Ability(id: "reminders", icon: "bell"), Ability(id: "lists", icon: "cart"),
                 Ability(id: "habits", icon: "checkmark.circle"), Ability(id: "focus", icon: "target"),
                 Ability(id: "weather", icon: "cloud.sun"), Ability(id: "future", icon: "envelope")]),
        ("money", [Ability(id: "spending", icon: "creditcard"),
                   Ability(id: "receipt", icon: "doc.text.viewfinder", hasPage: false)]),
        ("home", [Ability(id: "devices", icon: "house"), Ability(id: "robot", icon: RowIcon.her),
                  Ability(id: "radio", icon: "radio", hasPage: false)]),
        ("work", [Ability(id: "research", icon: "magnifyingglass", hasPage: false),
                  Ability(id: "forms", icon: "safari"), Ability(id: "tasks", icon: "checklist"),
                  Ability(id: "services", icon: "link"), Ability(id: "skills", icon: "book.pages"),
                  Ability(id: "suggestions", icon: "lightbulb")]),
        ("memory", [Ability(id: "people", icon: "person.2"), Ability(id: "photos", icon: "photo.on.rectangle"),
                    Ability(id: "tables", icon: "tablecells"), Ability(id: "listen", icon: "ear"),
                    Ability(id: "facts", icon: "brain"), Ability(id: "rules", icon: "text.badge.checkmark"),
                    Ability(id: "persona", icon: "theatermasks"), Ability(id: "idle", icon: "sparkles")]),
    ]

    @MainActor func name(_ lang: LanguageManager) -> String { lang.s("everything." + id) }
    @MainActor func words(_ lang: LanguageManager) -> String { lang.s("everything." + id + ".say") }

    /// The switches of the account: what is off for him is not offered.
    @MainActor func isOn(_ state: AppState) -> Bool {
        switch id {
        case "radio": return state.showsRadio
        case "forms": return state.showsBrowser
        case "services": return state.showsConnections
        case "tables": return state.showsTables || state.showsBoards
        case "tasks", "skills", "suggestions", "people", "listen", "rules", "idle":
            return LayoutCatalog.available(id, state)
        default: return true
        }
    }

    @MainActor @ViewBuilder var page: some View {
        switch id {
        case "lists": ItemsView(kind: KindsStore.shared.kindOrBare("shopping", .list))
        case "habits": ItemsView(kind: KindsStore.shared.kindOrBare("habits", .list))
        case "future": SchedulesView(kind: "message_to_future_self")
        case "spending": SpendingPage()
        case "devices": ControlView()
        case "forms": BrowserView()
        case "services": ConnectionsView()
        case "facts": LogView(kind: "fact")
        default: LayoutCatalog.destination(id)
        }
    }
}
