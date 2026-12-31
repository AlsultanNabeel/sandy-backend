import SwiftUI

/// The call's screen: whether it is open, and the button it grew out of, which it goes back into.
@MainActor
final class CallScreen: ObservableObject {
    static let shared = CallScreen()
    @Published var isOpen = false
    private(set) var from = ""

    func open(from place: String = "") {
        from = place
        isOpen = true
    }
}

extension EnvironmentValues {
    /// Where the call's screen and the buttons that open it find each other (`MainTabView`).
    @Entry var callSpace: Namespace.ID?
}

/// What the call's screen grows out of when it is opened from here.
private struct CallSource: ViewModifier {
    @Environment(\.callSpace) private var space
    let place: String

    func body(content: Content) -> some View {
        if let space { content.matchedTransitionSource(id: place, in: space) } else { content }
    }
}

extension View {
    func callSource(_ place: String) -> some View { modifier(CallSource(place: place)) }
}

/// «احكي»: the button that calls her, at the end of every field he asks her in.
struct TalkButton: View {
    @EnvironmentObject var lang: LanguageManager
    /// Which one it is, for the call to open out of.
    let place: String

    var body: some View {
        Button {
            Haptics.play(.listening)
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
            CallScreen.shared.open(from: place)
        } label: {
            HStack(spacing: Theme.Spacing.xs) {
                Image(systemName: "mic").symbol(17, weight: .semibold)
                Text(lang.s("tabs.talk")).font(Theme.Typography.label)
            }
            .foregroundColor(Theme.Colors.eye)
            .padding(.horizontal, Theme.Spacing.md)
            .frame(minHeight: 44)
            .background(Capsule().fill(Theme.Colors.bodyFill))
            .contentShape(Capsule())
        }
        .buttonStyle(PressScale())
        .callSource(place)
        .accessibilityLabel(lang.s("chat.liveCall"))
        .accessibilityIdentifier("talk")
    }
}
