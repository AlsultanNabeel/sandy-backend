import Foundation

private struct NodeListResponse: Decodable {
    let items: [Row]?
    let demo: Bool?

    struct Row: Decodable {
        let nodeId: String?
        let label: String?
        let capabilities: [String]?
        let outputs: [String]?
        let firmwareVersion: String?
        let online: Bool?
        let lastSeen: String?
        let pairedAt: String?
        let telemetry: [String: Any]?

        enum CodingKeys: String, CodingKey {
            case label, capabilities, outputs, online, telemetry
            case nodeId = "node_id"
            case firmwareVersion = "firmware_version"
            case lastSeen = "last_seen"
            case pairedAt = "paired_at"
        }

        private struct OutputRef: Decodable { let id: String }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            nodeId = try c.decodeIfPresent(String.self, forKey: .nodeId)
            label = try c.decodeIfPresent(String.self, forKey: .label)
            capabilities = try c.decodeIfPresent([String].self, forKey: .capabilities)
            firmwareVersion = try c.decodeIfPresent(String.self, forKey: .firmwareVersion)
            online = try c.decodeIfPresent(Bool.self, forKey: .online)
            lastSeen = try c.decodeIfPresent(String.self, forKey: .lastSeen)
            pairedAt = try c.decodeIfPresent(String.self, forKey: .pairedAt)
            // The server sends outputs as {id, kind}; an older body sent plain ids.
            if let objects = try? c.decode([OutputRef].self, forKey: .outputs) {
                outputs = objects.map(\.id)
            } else {
                outputs = (try? c.decode([String].self, forKey: .outputs)) ?? []
            }
            // قاموس مختلط الأنواع بينفكّ مفتاح مفتاح: قيمة ما بنقراها (قاموس `faults` أو `stacks`)
            // بتنشال لحالها بدل ما تفضّي كل التليمتري. غيابه مش خطأ: روبوت لسا ما بعت نبضة.
            if let raw = try? c.decode([String: OptionalTelemetry].self, forKey: .telemetry) {
                telemetry = raw.compactMapValues { $0.value?.any }
            } else {
                telemetry = nil
            }
        }
    }
}

/// One telemetry value, or nil for a kind the app does not read (a map, a list): decoding
/// never fails on it.
private struct OptionalTelemetry: Decodable {
    let value: TelemetryValue?
    init(from decoder: Decoder) throws { value = try? TelemetryValue(from: decoder) }
}

/// رقم أو بوليان — وسيط لأن Swift ما بيفكّ قاموسًا مختلط الأنواع لحاله.
private enum TelemetryValue: Decodable {
    case int(Int), bool(Bool), string(String)

    var any: Any {
        switch self {
        case .int(let v):    return NSNumber(value: v)
        case .bool(let v):   return v
        case .string(let v): return v
        }
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        // البوليان أولًا: true بينفكّ كـ Int(1) لو جرّبنا الرقم قبله.
        if let b = try? c.decode(Bool.self)   { self = .bool(b);   return }
        if let i = try? c.decode(Int.self)    { self = .int(i);    return }
        if let s = try? c.decode(String.self) { self = .string(s); return }
        throw DecodingError.dataCorruptedError(in: c, debugDescription: "unsupported telemetry value")
    }
}

private struct PairNodeResponse: Decodable {
    let nodeId: String?
    let already: Bool?
    let needsPresence: Bool?
    let sent: Bool?

    enum CodingKeys: String, CodingKey {
        case already, sent
        case nodeId = "node_id"
        case needsPresence = "needs_presence"
    }
}

private struct NodeIrLastResponse: Decodable {
    let code: String?
    let at: String?
}

extension APIClient {
    func getDevices() async throws -> ListResult<DeviceItem> {
        let r = try await request("/api/devices")
        let items = r["items"] as? [[String: Any]] ?? []
        let parsed: [DeviceItem] = items.compactMap { row in
            guard let name = row["name"] as? String, !name.isEmpty else { return nil }
            let transport = DeviceTransport.from(row["transport"] as? [String: Any] ?? [:])
            // نص أو رقم أو بوليان → نص؛ البوليان بيتحوّل on/off بدل 1/0.
            let state: String
            if let s = row["state"] as? String {
                state = s
            } else if let n = row["state"] as? NSNumber {
                if CFGetTypeID(n) == CFBooleanGetTypeID() {
                    state = n.boolValue ? "on" : "off"
                } else {
                    state = n.stringValue
                }
            } else {
                state = ""
            }
            return DeviceItem(name: name,
                              label: row["label"] as? String ?? name,
                              room: row["room"] as? String ?? "",
                              controlType: row["control_type"] as? String ?? "switch",
                              transport: transport,
                              meta: row["meta"] as? [String: Any] ?? [:],
                              state: state,
                              online: row["online"] as? Bool ?? false,
                              lastSeen: row["last_seen"] as? String ?? "")
        }
        return ListResult(items: parsed, demo: r["demo"] as? Bool ?? false)
    }

    // `name` معرّف ثابت مولّد من التسمية.
    @discardableResult
    func addDevice(name: String, label: String, controlType: String,
                   transport: DeviceTransport, room: String = "",
                   meta: [String: Any] = [:]) async throws -> String {
        var body: [String: Any] = [
            "name": name,
            "label": label,
            "control_type": controlType,
            "transport": transport.asDict,
        ]
        if !room.isEmpty { body["room"] = room }
        if !meta.isEmpty { body["meta"] = meta }
        let r = try await request("/api/devices", method: "POST", body: body)
        return r["name"] as? String ?? name
    }

    // بس الحقول غير nil حتى ما نمسح قيمة قائمة بالخطأ.
    func updateDevice(name: String, label: String? = nil, room: String? = nil,
                      controlType: String? = nil, transport: DeviceTransport? = nil,
                      meta: [String: Any]? = nil) async throws {
        var body: [String: Any] = [:]
        if let label { body["label"] = label }
        if let room { body["room"] = room }
        if let controlType { body["control_type"] = controlType }
        if let transport { body["transport"] = transport.asDict }
        if let meta { body["meta"] = meta }
        guard !body.isEmpty else { return }
        _ = try await request("/api/devices/\(URLEscape.segment(name))", method: "PATCH", body: body)
    }

    func deleteDevice(name: String) async throws {
        try await send("/api/devices/\(URLEscape.segment(name))", method: "DELETE")
    }

    // الأفعال: switch on|off؛ dimmer on|off|set؛ cover open|close|stop؛ media on|off|pause؛ enum set؛ ir send.
    func controlDevice(name: String, action: String, value: String? = nil) async throws {
        var body: [String: String] = ["action": action]
        if let value, !value.isEmpty { body["value"] = value }
        let r = try await request("/api/devices/\(URLEscape.segment(name))/control",
                                  method: "POST", body: body)
        try Self.reachedTheBoard(r)
    }

    /// The server answers 200 with `"sent": false` when the command never left it (the broker
    /// is down): that is not «done». An answer without the field (an older server) is taken as
    /// sent. A board it knows is gone is refused before that, 409 `device_offline`, which
    /// `isNotConnected` reads.
    static func reachedTheBoard(_ reply: [String: Any]) throws {
        if (reply["sent"] as? Bool) == false {
            throw APIError(message: L10nErrors.s("deviceNotSent"),
                           code: "not_sent", kind: .unknown)
        }
    }

    static func isNotConnected(_ error: APIError) -> Bool {
        error.code == "device_offline"
    }

    // الخادم بيصغّر الصورة ع ٢٤٠×٢٤٠ وبيحوّلها لصيغة الشاشة: فكّ الصور بياكل رام اللوح.
    func sendDeviceImage(name: String, jpegData: Data) async throws {
        try await send("/api/devices/\(URLEscape.segment(name))/image", method: "POST",
                       body: ["image_base64": jpegData.base64EncodedString()])
    }

    // يفضّي الحساب بس بيخلّيه (والروبوت يضل ملكه) — منفصل عن الحذف.
    func resetAccountData() async throws {
        struct Reply: Decodable { let ok: Bool? }
        let _: Reply = try await fetch("/api/account/reset", method: "POST",
                                       body: ["confirm": "RESET"])
    }

    // حذف نهائي — شرط إلزامي بمتجر أبل.
    func deleteAccount() async throws {
        struct Reply: Decodable { let ok: Bool? }
        let _: Reply = try await fetch("/api/account", method: "DELETE",
                                       body: ["confirm": "DELETE"])
    }

    // بترجع أول ما ينبعت الطلب؛ النتيجة الحقيقية بحقل `ssid` بالنبضة الجاية (اللوح بياخد لحد ٢٥ ث).
    @discardableResult
    func switchNodeWiFi(nodeId: String, ssid: String, password: String) async throws -> Int {
        // أسماء الحقول مطابقة لرد الخادم حرفيًا (`window_s`).
        struct Body: Encodable { let ssid: String; let password: String }
        struct Reply: Decodable { let ok: Bool?; let window_s: Int? }
        let r: Reply = try await fetch("/api/nodes/\(URLEscape.segment(nodeId))/wifi",
                                       method: "POST",
                                       body: Body(ssid: ssid, password: password))
        return r.window_s ?? 35
    }

    // هلّق نحفظ اسم الزر (وكود إن توفّر).
    func irLearn(name: String, button: String, code: String = "") async throws {
        try await send("/api/devices/\(URLEscape.segment(name))/ir-learn", method: "POST",
                       body: ["button": button, "code": code])
    }

    // ── وحدات ساندي (الربط) ──
    func getNodes() async throws -> ListResult<NodeItem> {
        let r: NodeListResponse = try await fetch("/api/nodes")
        let parsed: [NodeItem] = (r.items ?? []).compactMap { row in
            guard let id = row.nodeId, !id.isEmpty else { return nil }
            return NodeItem(nodeId: id,
                            label: row.label ?? id,
                            capabilities: row.capabilities ?? [],
                            outputs: row.outputs ?? [],
                            firmwareVersion: row.firmwareVersion ?? "",
                            online: row.online ?? false,
                            lastSeen: row.lastSeen ?? "",
                            pairedAt: row.pairedAt ?? "",
                            telemetry: NodeTelemetry(row.telemetry))
        }
        return ListResult(items: parsed, demo: r.demo ?? false)
    }

    // POST /api/nodes/pair → {ok,node_id,already} لوحدة إلك، أو {needs_presence,...} (202) لوحدة حرّة.
    @discardableResult
    func pairNode(code: String, label: String? = nil) async throws -> PairResult {
        var body: [String: String] = ["code": code]
        if let label, !label.isEmpty { body["label"] = label }
        let r: PairNodeResponse = try await fetch("/api/nodes/pair", method: "POST", body: body)
        return PairResult(nodeId: r.nodeId ?? "",
                          already: r.already ?? false,
                          needsPresence: r.needsPresence ?? false,
                          sent: r.sent ?? true)
    }

    // الخطوة التانية: الرمز اللي ظهر ع الشاشة. أخطاؤها بـ `APIError.code`.
    @discardableResult
    func confirmPairNode(code: String, presence: String, label: String? = nil) async throws -> PairResult {
        var body: [String: String] = ["code": code, "presence": presence]
        if let label, !label.isEmpty { body["label"] = label }
        let r: PairNodeResponse = try await fetch("/api/nodes/pair/confirm", method: "POST", body: body)
        return PairResult(nodeId: r.nodeId ?? "", already: r.already ?? false)
    }

    func renameNode(nodeId: String, label: String) async throws {
        try await send("/api/nodes/\(URLEscape.segment(nodeId))", method: "PATCH",
                       body: ["label": label])
    }

    // `board_wiped`: لو اللوح مطفي وقت الفك، بيضل فيه اسم شبكتك وكلمة سرّها.
    @discardableResult
    func unpairNode(nodeId: String) async throws -> Bool {
        struct Reply: Decodable { let board_wiped: Bool? }
        let r: Reply = try await fetch("/api/nodes/\(URLEscape.segment(nodeId))", method: "DELETE")
        return r.board_wiped ?? false
    }

    /// Re-keys his robot: its key is dropped and its key window opens again. The minutes the
    /// window stays open; the robot must be called within them to take its new key.
    func rekeyNode(nodeId: String) async throws -> Int {
        struct Reply: Decodable { let window_min: Int }
        let r: Reply = try await fetch("/api/devices/\(URLEscape.segment(nodeId))/rekey", method: "POST",
                                       body: [String: String]())
        return r.window_min
    }

    /// Asks his robot to check for a firmware update now (`POST /api/nodes/<id>/ota`), with
    /// `force` to install it even on a weak signal. Throws with `code` `already_asked`
    /// (asked within the minute), `offline` or `not_sent` when nothing went out.
    func checkNodeForUpdate(nodeId: String, force: Bool = false) async throws {
        try await send("/api/nodes/\(URLEscape.segment(nodeId))/ota", method: "POST",
                       body: ["force": force])
    }

    // تضع الوحدة بوضع التعلّم (تلتقط الضغطة القادمة).
    func nodeIrLearnStart(nodeId: String) async throws {
        let r = try await request("/api/nodes/\(URLEscape.segment(nodeId))/ir/learn",
                                  method: "POST", body: [String: String]())
        try Self.reachedTheBoard(r)
    }

    func nodeIrLast(nodeId: String) async throws -> (code: String, at: String) {
        let r: NodeIrLastResponse = try await fetch("/api/nodes/\(URLEscape.segment(nodeId))/ir/last")
        return (r.code ?? "", r.at ?? "")
    }
}
