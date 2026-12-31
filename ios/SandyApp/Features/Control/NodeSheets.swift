import SwiftUI

/// شيت الربط، بخطوتين.
///
/// الأولى: كود العلبة (إلزامي) واسم اختياري. لو الوحدة حرّة، **الكود لحاله ما
/// بيربط**: ساندي بتعرض ستّ أرقام ع شاشتها، والخطوة التانية بتطلبهن. هيك صورة
/// للعلبة ما بتكفي حدا ياخد روبوت غيره — لازم يكون واقف قدّامه.
struct NodePairSheet: View {
    @EnvironmentObject var lang: LanguageManager
    @Environment(\.dismiss) private var dismiss

    /// (الكود، الاسم?) → النتيجة. بيرمي عند الفشل.
    let onPair: (String, String?) async throws -> PairResult
    /// (الكود، رمز الشاشة، الاسم?). بيرمي عند الفشل.
    let onConfirm: (String, String, String?) async throws -> Void
    /// لما الخطوة الأولى صارت برّا الشيت (شاشة الحساب): الكود جاهز والشيت
    /// بيفتح ع خطوة الرمز مباشرة.
    var initialCode: String = ""
    var startAtPresence: Bool = false

    @State private var code = ""
    @State private var label = ""
    @State private var presence = ""
    @State private var askingPresence = false
    @State private var saving = false
    @State private var notice = ""
    @State private var hint = ""

    private var trimmedCode: String { code.trimmingCharacters(in: .whitespaces) }
    private var labelToSend: String? {
        let t = label.trimmingCharacters(in: .whitespaces)
        return t.isEmpty ? nil : t
    }

    var body: some View {
        SandySheet(title: lang.s("control.node.pairTitle"),
                   action: SheetAction(title: lang.s(askingPresence ? "control.node.presenceSubmit"
                                                                    : "control.node.pairSubmit"),
                                       enabled: askingPresence ? presence.count == CodeField.length
                                                               : !trimmedCode.isEmpty,
                                       busy: saving) { askingPresence ? confirm() : pair() },
                   detents: [.large]) {
            VStack(alignment: .leading, spacing: Theme.Spacing.lg) {
                Text(lang.s(askingPresence ? "control.node.presenceHeader" : "control.node.pairHeader"))
                    .foregroundColor(Theme.Colors.text)

                if askingPresence {
                    SandyGroup(title: lang.s("control.node.presenceField"), note: hint.isEmpty ? nil : hint) {
                        CodeField(label: lang.s("control.node.presenceField"), code: $presence)
                    }
                    Button(lang.s("control.node.presenceResend")) { pair() }
                        .buttonStyle(.sandyLink)
                        .disabled(saving)
                } else {
                    fieldCard(title: lang.s("control.node.code")) {
                        TextField(lang.s("control.node.codePlaceholder"), text: $code)
                            .autocorrectionDisabled()
                            .textInputAutocapitalization(.characters)
                    }
                    fieldCard(title: lang.s("control.node.labelField")) {
                        TextField(lang.s("control.node.labelPlaceholder"), text: $label)
                    }
                }

                if !notice.isEmpty {
                    SandyNotice(notice, kind: .gentleWarning)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: notice)
            .animation(Animation.easeInOut(duration: 0.25).reduced, value: askingPresence)
        }
        .environment(\.layoutDirection, lang.lang.layoutDirection)
        .onAppear {
            if code.isEmpty && !initialCode.isEmpty { code = initialCode }
            if startAtPresence && !askingPresence {
                askingPresence = true
                hint = lang.s("control.node.presenceHint")
            }
        }
    }

    private func pair() {
        guard !trimmedCode.isEmpty else { return }
        saving = true
        notice = ""
        Task {
            do {
                let res = try await onPair(trimmedCode, labelToSend)
                if res.needsPresence {
                    presence = ""
                    askingPresence = true
                    // الخادم ما قدر يوصّلها: غالبًا مطفية أو مش ع النت. بنقول
                    // هيك بدل ما نخلّيه يستنّى رقم ما رح يطلع.
                    hint = lang.s(res.sent ? "control.node.presenceHint"
                                           : "control.node.presenceNotSent")
                    saving = false
                } else {
                    dismiss()
                }
            } catch {
                if !error.isCancellation { notice = message(for: error) }
                saving = false
            }
        }
    }

    private func confirm() {
        guard presence.count == CodeField.length else { return }
        saving = true
        notice = ""
        Task {
            do {
                try await onConfirm(trimmedCode, presence, labelToSend)
                dismiss()
            } catch {
                if !error.isCancellation { notice = message(for: error) }
                saving = false
            }
        }
    }

    /// كل رمز خطأ بجملته — «الرمز غلط» و«انتهت صلاحيته» بيوجّهوا لخطوتين مختلفتين.
    private func message(for error: Error) -> String {
        switch (error as? APIError)?.code ?? "" {
        case "presence_wrong":    return lang.s("control.node.presenceWrong")
        case "presence_expired",
             "presence_missing",
             "presence_locked":   return lang.s("control.node.presenceExpired")
        case "already_claimed":   return lang.s("control.node.alreadyClaimed")
        case "one_robot":         return lang.s("control.node.oneRobot")
        case "not_connected":     return lang.s("control.node.notConnected")
        case "too_many_attempts": return lang.s("control.node.tooMany")
        default:                  return lang.s("control.node.pairFailed")
        }
    }

    @ViewBuilder
    private func fieldCard<Content: View>(title: String,
                                          @ViewBuilder content: @escaping () -> Content) -> some View {
        SandyGroup(title: title) { content().sandyField() }
    }
}
