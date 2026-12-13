import SwiftUI

/// تبويب ساندي — الشات هو السطح الأساسي، والبحث وتوليد الصور بمتناول اليد عبر
/// مبدّل وضع علوي.
struct SandyHubView: View {
    @EnvironmentObject var lang: LanguageManager

    /// وضع الهَب — محادثة (افتراضي) / بحث / صور.
    enum Mode: String, CaseIterable { case chat, search, images }
    @State private var mode: Mode = .chat
    /// He is typing in the chat: the picker steps aside so more of the chat shows.
    @State private var chatTyping = false

    var body: some View {
        VStack(spacing: 0) {
            if !(mode == .chat && chatTyping) {
                modePicker
                    .padding(.horizontal, Theme.Spacing.md)
                    .padding(.top, Theme.Spacing.sm)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }

            // العرض المختار يملأ باقي المساحة — كل واجهة تجيب عنوانها وتولباراتها
            // الخاصة (مثلاً سجل الشات + زر صوت ساندي يظهروا بوضع المحادثة فقط).
            switch mode {
            case .chat:   ChatView(typing: $chatTyping)
            case .search: SearchView()
            case .images: ImagesView()
            }
        }
    }

    private var modePicker: some View {
        Picker("", selection: $mode) {
            Text(lang.s("sandy.mode.chat")).tag(Mode.chat)
            Text(lang.s("sandy.mode.search")).tag(Mode.search)
            Text(lang.s("sandy.mode.images")).tag(Mode.images)
        }
        .pickerStyle(.segmented)
    }
}
