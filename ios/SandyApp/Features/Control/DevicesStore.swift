import AppIntents
import SwiftUI

/// «Check for updates» on his robot shows only with the `ota_button` switch (`ota_check.py`).
enum RobotUpdateAccess {
    static let flag = "ota_button"

    static func shows(on: Set<String>) -> Bool { on.contains(flag) }
}

/// يملك الأجهزة + الوحدات والجلب والتحكّم والتعديلات، مستقل عن دورة حياة الشاشة.
/// الجلب بمهمة مملوكة للستور فإلغاء السحب ما يلغيه، والتحكّم متفائل ثم مصالحة.
@MainActor
final class DevicesStore: LoadableStore {
    @Published var devices: [DeviceItem] = []
    @Published var nodes: [NodeItem] = []
    /// His timed device commands («طفّي المكيف بعد ساعة»), soonest first.
    @Published private(set) var timers: [DeviceTimer] = []

    private var loadTask: Task<Void, Never>?
    /// ذيل طابور أوامر التحكّم التسلسلي — كل أمر ينتظره قبل ما ينفّذ، فالأوامر
    /// المتتابعة توصل العتاد بالترتيب بلا تسابق ولا إلغاء.
    private var commandChain: Task<Void, Never>?
    /// The reload after the last command of a burst (`control`).
    private var reconcile: Task<Void, Never>?
    /// What each device was last set to while its command is on the way, and which command.
    private var pending: [String: (state: String, generation: Int)] = [:]
    /// The state before the commands on their way, moved on by each one that went: what a
    /// device shows again when its latest did not.
    private var known: [String: String] = [:]
    /// جيل آخر ضغطة تحكّم — نصالح (نعيد الجلب) مرة وحدة بعد آخر ضغطة بالدفعة
    /// فقط، بدل إعادة جلب لكل ضغطة (كانت تسبّب عاصفة إعادات ورسائل خطأ عابرة).
    private var controlGeneration = 0

    /// تجميع الأجهزة حسب الغرفة (الفاضية تتجمّع تحت "بدون غرفة")، مرتّبة بالاسم.
    struct RoomGroup { let room: String; let devices: [DeviceItem] }
    /// أجزاء الروبوت نفسه — بيتزرعوا بأسماء ثابتة من `node_provision.PART_CATALOGUE`.
    ///
    /// السبب إنه هاد الفرز موجود: صفحة التحكّم كانت بتحطّ رقبة ساندي ووشها
    /// ومايكاتها بنفس القائمة مع لمبة الصالة والمروحة. هدول إشيان مختلفان —
    /// الأول جسمها، والتاني بيتك — والخلط بينهن بيعمل قائمة طويلة ما إلها
    /// موضوع واحد.
    ///
    /// البادئة هي المعيار لأنها هي اللي بيكتبها الخادم: `sandy_` للروبوت. جهاز
    /// أضافه المالك بإيده ما بيبلّش فيها، فبيضل بالبيت وين مكانه.
    static let robotPrefix = "sandy_"

    nonisolated static func isRobotPart(_ device: DeviceItem) -> Bool {
        device.name.hasPrefix(robotPrefix)
    }

    /// أجهزة البيت وبس — بلا أجزاء الروبوت.
    var homeDevices: [DeviceItem] { devices.filter { !Self.isRobotPart($0) } }

    /// أجزاء الروبوت وبس.
    var robotDevices: [DeviceItem] { devices.filter { Self.isRobotPart($0) } }

    /// أجهزة البيت مجموعة حسب الغرفة. الروبوت إله صفحته.
    var roomGroups: [RoomGroup] { groups(of: homeDevices) }

    private func groups(of list: [DeviceItem]) -> [RoomGroup] {
        let grouped = Dictionary(grouping: list) { $0.room }
        return grouped
            .map { RoomGroup(room: $0.key, devices: $0.value) }
            .sorted { a, b in
                // الغرف المسمّاة أولًا (أبجديًا)، و"بدون غرفة" آخرًا.
                if a.room.isEmpty != b.room.isEmpty { return !a.room.isEmpty }
                return a.room < b.room
            }
    }

    func loadTimers(api: APIClient) async {
        guard let rows = try? await api.schedules(kind: "scene") else { return }
        timers = DeviceTimer.make(rows)
    }

    /// Gone from the list once the server (or the phone's outbox) has it, as a reminder's cancel.
    func cancelTimer(api: APIClient, _ timer: DeviceTimer) async {
        do {
            try await api.deleteSchedule(id: timer.id)
            Haptics.play(.selection)
            timers.removeAll { $0.id == timer.id }
        } catch {
            notify("control.timers.cancelFailed")
        }
    }

    func load(api: APIClient) async {
        loadTask?.cancel()
        let gen = beginLoad()
        let task = Task { @MainActor in
            defer { endLoad(gen) }
            do {
                // نجلب الأجهزة والوحدات بالتوازي.
                async let devRes = api.getDevices()
                async let nodeRes = api.getNodes()
                let dev = try await devRes
                let nod = try await nodeRes
                guard isCurrentLoad(gen) else { return }
                // A command still on its way keeps the state it asked for: this answer may
                // predate it.
                // One removed with «تراجع» still offered stays out until its delete is sent.
                devices = dev.filter { !UndoCenter.shared.hidden.contains("device:" + $0.name) }.map { d in
                    guard let asked = pending[d.name] else { return d }
                    var shown = d
                    shown.state = asked.state
                    return shown
                }
                nodes = nod
            } catch {
                if !error.isCancellation, isCurrentLoad(gen) {
                    notify("control.loadFailed")
                }
            }
        }
        loadTask = task
        await task.value
    }

    /// What a device shows the moment it is pressed, before the server answers.
    static func shownState(_ state: String, action: String, value: String?) -> String {
        switch action {
        case "on", "off":     return action
        case "set":           return value ?? state
        case "open":          return "open"
        case "close":         return "close"
        default:              return state
        }
    }

    // ── التحكّم (متفائل: نعكس الحالة فورًا ثم نصالح بإعادة الجلب) ──
    // الأوامر تُنفَّذ بطابور تسلسلي (FIFO): كل ضغطة تنتظر اللي قبلها تخلص، فعشر
    // ضغطات سريعة توصل العتاد بالترتيب بلا تسابق — ولا يُلغى أي أمر.
    func control(api: APIClient, device: DeviceItem, action: String, value: String? = nil) {
        // تحديث متفائل للحالة المعروضة.
        controlGeneration &+= 1
        let myGeneration = controlGeneration
        var asked: String?
        if let idx = devices.firstIndex(where: { $0.id == device.id }) {
            if pending[device.name] == nil { known[device.name] = devices[idx].state }
            devices[idx].state = Self.shownState(devices[idx].state, action: action, value: value)
            asked = devices[idx].state
            pending[device.name] = (devices[idx].state, myGeneration)
        }
        // اربط الأمر بذيل الطابور: ينتظر السابق ثم ينفّذ. فشل أمر ما يوقف الطابور.
        let previous = commandChain
        let command = Task { @MainActor in
            await previous?.value
            defer {
                // This device's latest command is done: the next refresh is the truth again.
                if self.pending[device.name]?.generation == myGeneration {
                    self.pending[device.name] = nil
                }
            }
            do {
                try await api.controlDevice(name: device.name, action: action, value: value)
                if let asked { known[device.name] = asked }
            } catch let error as APIError where APIClient.isNotConnected(error) {
                putBack(device.name, myGeneration)
                notify("control.notConnected")
            } catch let error as APIError where error.code == "not_sent" {
                putBack(device.name, myGeneration)
                notify("control.notReached")
            } catch {
                putBack(device.name, myGeneration)
                if !error.isCancellation {
                    notify("control.controlFailed")
                }
            }
        }
        commandChain = command
        // مصالحة واحدة للدفعة كلها: آخر ضغطة بس تعيد الجلب بعد ما يفضى الطابور.
        reconcile = Task { @MainActor in
            await command.value
            guard myGeneration == controlGeneration else { return }
            await load(api: api)
        }
    }

    /// Returns once nothing this store sent is still on its way: the commands, the reload after
    /// them and a load, with every retry the client makes for them. A test ends on it, so none of
    /// its requests lands in the next one.
    func settled() async {
        await commandChain?.value
        await reconcile?.value
        await loadTask?.value
    }

    /// The command did not go: the tile shows what it was, unless he pressed again since.
    private func putBack(_ name: String, _ generation: Int) {
        guard pending[name]?.generation == generation, let was = known[name],
              let i = devices.firstIndex(where: { $0.name == name }) else { return }
        devices[i].state = was
    }

    // ── إضافة/تعديل/حذف جهاز ──
    func add(api: APIClient, draft: DeviceDraft) async throws {
        try await api.addDevice(name: draft.name, label: draft.label,
                                controlType: draft.controlType, transport: draft.transport,
                                room: draft.room, meta: draft.meta)
        await load(api: api)
        refreshSiriDevices()
    }

    func update(api: APIClient, device: DeviceItem, draft: DeviceDraft) async throws {
        try await api.updateDevice(name: device.name, label: draft.label, room: draft.room,
                                   controlType: draft.controlType, transport: draft.transport,
                                   meta: draft.meta)
        await load(api: api)
        refreshSiriDevices()
    }

    /// Gone at once with «تراجع» on the bar; the server hears of it when the offer ends.
    func delete(api: APIClient, device: DeviceItem) {
        let idx = devices.firstIndex { $0.id == device.id } ?? 0
        let key = "device:" + device.name
        devices.removeAll { $0.id == device.id }
        UndoCenter.shared.offer(String(format: LanguageManager.shared.s("blocks.deletedToast"), device.label),
                                icon: "trash", hiding: key,
                                undo: {
                                    guard !self.devices.contains(where: { $0.id == device.id }) else { return }
                                    self.devices.insert(device, at: min(idx, self.devices.count))
                                },
                                commit: {
                                    do {
                                        try await api.deleteDevice(name: device.name)
                                        self.refreshSiriDevices()
                                    } catch {
                                        self.notify("control.deleteFailed")
                                        await self.load(api: api)
                                    }
                                })
    }

    /// تنبيه سيري إنّ قائمة الأجهزة تغيّرت حتى تعيد سحبها بدل ما تضل على
    /// النسخة المخزّنة (بدونها الجهاز الجديد بيتأخّر يظهر بالأوامر الصوتية).
    private func refreshSiriDevices() {
        SandyShortcuts.updateAppShortcutParameters()
    }

    // ── الوحدات: ربط/تسمية/فكّ ──
    /// الخطوة الأولى. لو رجعت `needsPresence` الشيت بيطلب الرمز اللي ع شاشتها
    /// وبينادي `confirmPair`؛ غير هيك الربط خلص هون.
    @discardableResult
    func pair(api: APIClient, code: String, label: String?) async throws -> PairResult {
        let res = try await api.pairNode(code: code, label: label)
        if res.needsPresence { return res }
        if res.already { notify("control.node.already") }
        await load(api: api)
        return res
    }

    func confirmPair(api: APIClient, code: String, presence: String, label: String?) async throws {
        _ = try await api.confirmPairNode(code: code, presence: presence, label: label)
        await load(api: api)
    }

    /// A robot part's own name (its menu renames, it does not delete: the next heartbeat
    /// would bring it back).
    func rename(api: APIClient, device: DeviceItem, label: String) async throws {
        try await api.updateDevice(name: device.name, label: label)
        await load(api: api)
    }

    func rename(api: APIClient, node: NodeItem, label: String) async throws {
        try await api.renameNode(nodeId: node.nodeId, label: label)
        await load(api: api)
    }

    /// Asked to confirm first (the card does). When the board was off and kept its Wi-Fi
    /// and keys, says so: it must be released again while connected before it changes hands.
    func unpair(api: APIClient, node: NodeItem) async {
        nodes.removeAll { $0.id == node.id }
        do {
            let wiped = try await api.unpairNode(nodeId: node.nodeId)
            await load(api: api)
            if !wiped { notify("account.sell.offline") }
        } catch {
            notify("control.deleteFailed")
            await load(api: api)
        }
    }

    /// The robot asked to check for an update, while the ask is on its way.
    @Published var checkingUpdate: String?

    /// «Check for updates», or with `force` «update now» (installs even on a weak signal): the
    /// server asks his robot once a minute at most for each; what came of it is said in the
    /// notice.
    func checkForUpdate(api: APIClient, node: NodeItem, force: Bool = false) async {
        guard checkingUpdate == nil else { return }
        checkingUpdate = node.nodeId
        defer { checkingUpdate = nil }
        do {
            try await api.checkNodeForUpdate(nodeId: node.nodeId, force: force)
            notify(force ? "control.node.update.forced" : "control.node.update.asked")
        } catch let error as APIError where error.code == "already_asked" {
            notify("control.node.update.already")
        } catch let error as APIError where error.code == "offline" {
            notify("control.node.update.offline")
        } catch let error as APIError where error.code == "weak_signal" {
            notify("control.node.update.weak")
        } catch let error as APIError where error.code == "turned_down" {
            notify("control.node.update.turnedDown")
        } catch let error where error.isCancellation {
            return
        } catch {
            notify("control.node.update.failed")
        }
    }

    // ── تعلّم زر ريموت فعليًّا: ضع الوحدة بوضع التعلّم، استفتِ آخر كود التُقط،
    //    ثم اربطه بالزر. يشتغل فقط لجهاز أشعة مربوط بوحدة. ──
    @Published var learning = false

    func learnIR(api: APIClient, device: DeviceItem, button: String) {
        let name = button.trimmingCharacters(in: .whitespaces)
        let nodeId = device.transport.nodeId
        guard !name.isEmpty else { return }
        guard !nodeId.isEmpty else {
            notify("control.ir.needNode")
            return
        }
        guard !learning else { return }
        learning = true
        Task { @MainActor in
            defer { learning = false }
            do {
                let baseline = try? await api.nodeIrLast(nodeId: nodeId)
                try await api.nodeIrLearnStart(nodeId: nodeId)
                // استفتِ حتى عشر ثوانٍ عن كود جديد (الـ at تغيّر + كود غير فاضي).
                for _ in 0..<10 {
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                    let last = try await api.nodeIrLast(nodeId: nodeId)
                    if !last.code.isEmpty && last.at != (baseline?.at ?? "") {
                        try await api.irLearn(name: device.name, button: name, code: last.code)
                        await load(api: api)
                        return
                    }
                }
                notify("control.ir.learnTimeout")
            } catch let error as APIError where error.code == "not_sent" {
                notify("control.notReached")
            } catch {
                notify("control.ir.learnFailed")
            }
        }
    }
}
