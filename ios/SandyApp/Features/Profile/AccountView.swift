import SwiftUI

/// حسابك وروبوتك — وكيف تتخلّى عن الاتنين.
///
/// **الشاشة كلها مبنية حوالين لحظتين ما حدا بيفكّر فيهن وهو بيبني:** لمّا تبيع
/// الروبوت، ولمّا تقرّر تمشي.
///
/// البيع بده إشيين مش واحد. فكّ الملكية ع الخادم بيخلّي المشتري يقدر يربط. بس
/// اللوح نفسه بيضلّ حافظ **اسم شبكتك وكلمة سرّها** بذاكرته — فالمشتري بيشغّله
/// وهو بيحاول يدخل ع شبكة ببيتك. عشان هيك الزرّ بيمسح اللوح كمان، وبيقولك إذا
/// وصلته الرسالة: لوح مطفي وقتها بينباع وجوّاه بياناتك.
///
/// والحذف حذف. الحساب فيه بصمة صوتك ويومياتك وصورك ومصاريفك وكل جملة حكيتها
/// لساندي — «تعطيل» مش جواب أمين لحدا طالب إنّ هاد يروح. وأبل بترفض التطبيق
/// أصلًا بدون هالزرّ.
struct AccountView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager

    @State private var code = ""
    @State private var nodes: [NodeItem] = []
    @State private var notice = ""
    @State private var busy = false
    @State private var endingOthers = false
    /// His account opens with a password, so there is one to change.
    @State private var hasPassword = false
    /// "delete" or "reset", asked in a bubble.
    @State private var asking: Ask?
    @State private var sellNode: NodeItem?
    /// الكود اللي بدّه خطوة الرمز ع شاشتها (إثبات الحضور)، وهل الشيت مفتوح.
    @State private var presenceCode = ""
    @State private var askingPresence = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                pairSection
                if !nodes.isEmpty { robotsSection }
                if hasPassword { ChangePasswordRow() }
                devicesSection
                dangerSection
                if !notice.isEmpty { SandyNotice(notice, kind: .gentleWarning) }
            }
            .padding(Theme.Spacing.lg)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(SandyBackground())
        .navigationTitle(lang.s("account.title"))
        .task { await reload() }
    }

    // ── ربط روبوت ────────────────────────────────────────────────────────────

    private var pairSection: some View {
        SandyGroup(title: lang.s("account.pair")) {
            QuietNote(lang.s("account.pair.hint"))

            TextField(lang.s("account.pair.code"), text: $code)
                .sandyField()
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()

            SandyButton(title: lang.s("account.pair.button"), isLoading: busy) {
                Task { await pair() }
            }
            .disabled(code.trimmingCharacters(in: .whitespaces).isEmpty || busy)
        }
    }

    // ── روبوتاتك ─────────────────────────────────────────────────────────────

    private var robotsSection: some View {
        SandyGroup(title: lang.s("account.robots")) {
            ForEach(nodes, id: \.nodeId) { n in
                SandyRow(icon: n.online ? "wifi" : "wifi.slash", title: n.label.isEmpty ? n.nodeId : n.label,
                         detail: n.nodeId) {
                    Button(lang.s("account.sell")) { sellNode = n }.buttonStyle(.sandy(.link, wide: false))
                }
            }
        }
        // تأكيد لأنّ الفعل ما إله رجعة من التطبيق: بعده بدك تكون ماسك اللوح.
        .smallSheet(item: $sellNode) { n, close in
            ConfirmCard(title: lang.s("account.sell.confirm"), note: lang.s("account.sell.warn"),
                        action: lang.s("account.sell"), dismiss: close) {
                Task { await unpair(n) }
            }
        }
    }

    // ── الأجهزة التانية ──────────────────────────────────────────────────────

    /// A lost phone, or one he gave away: its session ends without deleting the account.
    private var devicesSection: some View {
        SandyGroup(title: lang.s("account.others")) {
            QuietNote(lang.s("account.others.warn"))
            SandyButton(title: lang.s("account.others.button"), weight: .second, isLoading: endingOthers) {
                Task { await signOutOthers() }
            }
            .disabled(endingOthers)
        }
    }

    // ── حذف الحساب ───────────────────────────────────────────────────────────

    private var dangerSection: some View {
        SandyGroup(title: lang.s("account.danger")) {

            // «صفّر» قبل «احذف»، وهاد ترتيب مقصود.
            //
            // أغلب اللي بيوصل لهون بدّه يفضّي مش يمشي. لو الحذف كان الخيار
            // الوحيد، رح يحذف حسابه عشان يمسح محادثة — ويخسر روبوته معها.
            QuietNote(lang.s("account.reset.warn"))
            SandyButton(title: lang.s("account.reset"), weight: .second) {
                asking = Ask(id: "reset")
            }

            Spacer().frame(height: Theme.Spacing.md)

            QuietNote(lang.s("account.delete.warn"))
            Button(lang.s("account.delete")) { asking = Ask(id: "delete") }
                .buttonStyle(.sandyLink)
        }
        .sheet(isPresented: $askingPresence) {
            NodePairSheet(
                onPair: { code, label in
                    try await state.api.pairNode(code: code, label: label)
                },
                onConfirm: { code, presence, label in
                    _ = try await state.api.confirmPairNode(code: code, presence: presence,
                                                            label: label)
                    await reload()
                },
                initialCode: presenceCode,
                startAtPresence: true)
            .environmentObject(lang)
        }
        .smallSheet(item: $asking) { ask, close in
            let key = ask.id == "delete" ? "account.delete" : "account.reset"
            ConfirmCard(title: lang.s(key + ".confirm"), note: lang.s(key + ".warn"),
                        action: lang.s(key), dismiss: close) {
                Task { if ask.id == "delete" { await deleteAccount() } else { await resetData() } }
            }
        }
    }

    // ── الأفعال ──────────────────────────────────────────────────────────────

    private func reload() async {
        // A read that failed says nothing about his robots: the ones shown stay.
        if let fresh = try? await state.api.getNodes() { nodes = fresh }
        if let details = try? await state.api.signInDetails() { hasPassword = details.hasPassword }
    }

    private func pair() async {
        busy = true; notice = ""
        defer { busy = false }
        do {
            let trimmed = code.trimmingCharacters(in: .whitespaces)
            let res = try await state.api.pairNode(code: trimmed, label: nil)
            if res.needsPresence {
                // الوحدة حرّة: الربط بيكمل بالرمز اللي ع شاشتها.
                presenceCode = trimmed
                askingPresence = true
                return
            }
            code = ""
            await reload()
        } catch {
            // `already_claimed` بيستاهل جملته الخاصة: «هاد الروبوت مربوط بحساب
            // تاني» شغلة بتقدر تعملها (ارجع لصاحبه يفكّه)، و«فشل الربط» لأ.
            //
            // المطابقة على `code` — الرمز الآلي — مش على `message`. كانت على
            // النص، فأول ما يبعت الخادم جملة عربية جنب الرمز بتفشل بصمت
            // وبتنزل ع «فشل الربط» العامة.
            let m = (error as? APIError)?.code ?? ""
            notice = m == "already_claimed" ? lang.s("account.pair.taken")
                   : m == "too_many_attempts" ? lang.s("account.pair.tooMany")
                   : lang.s("account.pair.failed")
        }
    }

    private func unpair(_ n: NodeItem) async {
        sellNode = nil
        do {
            let wiped = try await state.api.unpairNode(nodeId: n.nodeId)
            notice = wiped ? lang.s("account.sell.done") : lang.s("account.sell.offline")
            await reload()
        } catch {
            notice = lang.s("account.sell.failed")
        }
    }

    private func signOutOthers() async {
        endingOthers = true; notice = ""
        defer { endingOthers = false }
        do {
            try await state.api.signOutOthers(pushToken: NotificationManager.shared.lastDeviceToken)
            notice = lang.s("account.others.done")
        } catch {
            notice = lang.s("account.others.failed")
        }
    }

    private func resetData() async {
        do {
            // Unsent changes wait for it, and go only once it went through: a reset that failed
            // keeps them, one that began never has them bring rows back.
            try await Outbox.shared.paused {
                do {
                    try await state.api.resetAccountData()
                } catch {
                    if Self.isPartial(error) { Outbox.shared.discard() }
                    throw error
                }
                Outbox.shared.discard()
            }
            state.resetLocalData()
            // This screen goes with the rebuilt main screen; the «done» shows on the new one.
            NoticeCenter.shared.post(lang.s("account.reset.done"))
        } catch {
            notice = lang.s(Self.isPartial(error) ? "account.reset.partial" : "account.reset.failed")
            await Outbox.shared.drain(state.api)
        }
    }

    private func deleteAccount() async {
        do {
            try await state.api.deleteAccount()
            state.signOut()
        } catch {
            notice = lang.s(Self.isPartial(error) ? "account.delete.partial" : "account.delete.failed")
        }
    }

    /// The server erased some of it and kept the rest: asking again carries on.
    private static func isPartial(_ error: Error) -> Bool {
        (error as? APIError)?.code == "partial"
    }
}
