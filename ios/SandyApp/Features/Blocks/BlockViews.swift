import SwiftUI

// The three generic screens: one for any list, one for reminders, one for the log.
// What makes "shopping" look like shopping comes from the kinds table, not from code.

/// Short, language-aware date for a row ("اليوم ٥:٣٠ م", "12 Oct").
enum BlockDate {
    static func text(_ iso: String?) -> String? {
        guard let iso, let date = NotificationManager.parseISOOrDay(iso) else { return nil }
        let style = Date.FormatStyle(date: .abbreviated, time: .shortened)
            .locale(AppLocale.current)
        return date.formatted(style)
    }
}

// MARK: - Shared bits

/// Offline banner + Sandy's notice, the same on every block screen.
struct BlockNotices: View {
    @ObservedObject var store: LoadableStore

    var body: some View {
        if store.offline {
            OfflineBanner().padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
        }
        if !store.notice.isEmpty {
            SandyNotice(store.notice, kind: .gentleWarning)
                .padding(.horizontal, Theme.Spacing.md).padding(.top, Theme.Spacing.sm)
        }
    }
}

extension View {
    /// A row on the block screens: flat, one card level, as tight as its 44-point tick allows.
    func blockCard() -> some View {
        padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .frame(maxWidth: .infinity, minHeight: 52, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.Colors.card))
    }

    /// A clear, separator-less list row with the block screens' insets.
    func blockRow() -> some View {
        listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Theme.Spacing.xs, leading: Theme.Spacing.md,
                                      bottom: Theme.Spacing.xs, trailing: Theme.Spacing.md))
    }
}

/// What the screen reader says for list rows, shared by the lists and Today.
@MainActor
enum A11yText {
    static func item(_ item: ListItem) -> String {
        let lang = LanguageManager.shared
        var parts = [item.text]
        if let qty = item.quantity {
            parts.append(String(format: lang.s("blocks.quantity"),
                                [AppLocale.number(qty), item.unit].compactMap { $0 }.joined(separator: " ")))
        }
        if let due = BlockDate.text(item.due) { parts.append(due) }
        if item.repeatRule != nil { parts.append(lang.s("a11y.repeats")) }
        if item.priority == "high" { parts.append(lang.s("a11y.important")) }
        return parts.joined(separator: lang.s("common.listSeparator"))
    }

    static func reminderActions(_ item: ScheduleItem, store: SchedulesStore,
                                api: APIClient) -> [(name: String, run: () -> Void)] {
        let lang = LanguageManager.shared
        var out: [(name: String, run: () -> Void)] = [
            (lang.s("a11y.snooze15"), { store.snooze(api: api, item, minutes: 15) }),
            (lang.s("a11y.snoozeHour"), { store.snooze(api: api, item, minutes: 60) }),
        ]
        if (item.recurrence ?? "").isEmpty {
            out.append((lang.s("a11y.markDone"), { store.complete(api: api, item) }))
        }
        out.append((lang.s("a11y.delete"), { store.delete(api: api, item) }))
        return out
    }
}
