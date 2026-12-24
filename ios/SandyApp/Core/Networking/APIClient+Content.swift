import Foundation

extension APIClient {
    /// A value that arrives as string or number, surfaced as String (the room sends brightness as "85" or 85).
    private struct FlexString: Decodable {
        let value: String
        init(from decoder: Decoder) throws {
            let c = try decoder.singleValueContainer()
            if let s = try? c.decode(String.self) {
                value = s
            } else if let i = try? c.decode(Int.self) {
                value = String(i)
            } else if let d = try? c.decode(Double.self) {
                value = String(d)
            } else {
                value = ""
            }
        }
    }

    private struct ScenesResponse: Decodable {
        let items: [Row]?
        struct Row: Decodable {
            let name: String?
            let label: String?
            let icon: String?
            let actions: [Action]?
            struct Action: Decodable {
                let device: String?
                let value: FlexString?
            }
        }
    }

    func getScenes() async throws -> [DeviceScene] {
        let r: ScenesResponse = try await fetch("/api/life/scenes")
        let parsed: [DeviceScene] = (r.items ?? []).compactMap { row in
            guard let name = row.name, !name.isEmpty else { return nil }
            let acts = (row.actions ?? []).map { a in
                SceneAction(device: a.device ?? "", value: a.value?.value ?? "")
            }
            return DeviceScene(name: name,
                               label: row.label ?? name,
                               icon: row.icon ?? "🎛️",
                               actions: acts)
        }
        return parsed
    }

    private struct SceneName: Encodable {
        let name: String
    }

    private struct SceneActionBody: Encodable {
        let device: String
        let value: String
    }

    private struct ApplySceneResponse: Decodable {
        let ok: Bool?
        let online: Bool?
        let offline: [String]?
        let skipped: [String]?
    }

    // ok = طُبّق المشهد، online = وصل لجهاز واحد على الأقل، passedOver = اللي تخطّاه: أجهزة لوحها
    // غايب، والكلمات القديمة (متل ضو الغرفة) اللي ما في جهاز عنده إلها.
    @discardableResult
    func applyScene(name: String) async throws -> SceneApplied {
        let r: ApplySceneResponse = try await fetch("/api/life/scenes/apply", method: "POST",
                                                    body: SceneName(name: name))
        return SceneApplied(ok: r.ok ?? false, online: r.online ?? false,
                            passedOver: (r.offline ?? []) + (r.skipped ?? []))
    }

    struct SceneApplied {
        let ok: Bool
        let online: Bool
        let passedOver: [String]
    }

    private struct SceneCreate: Encodable {
        let name: String
        let label: String
        let icon: String
        let actions: [SceneActionBody]
    }

    // (للمالك فقط)
    func addScene(name: String, label: String, icon: String, actions: [SceneAction]) async throws {
        try await send("/api/life/scenes", method: "POST",
                       body: SceneCreate(name: name, label: label, icon: icon,
                                         actions: actions.map { SceneActionBody(device: $0.device, value: $0.value) }))
    }

    private struct SceneActionsBody: Encodable {
        let name: String
        let actions: [SceneActionBody]
    }

    func setSceneActions(name: String, actions: [SceneAction]) async throws {
        try await send("/api/life/scenes/actions", method: "POST",
                       body: SceneActionsBody(name: name,
                                              actions: actions.map {
                                                  SceneActionBody(device: $0.device, value: $0.value)
                                              }))
    }

    func deleteScene(name: String) async throws {
        try await send("/api/life/scenes/delete", method: "POST", body: SceneName(name: name))
    }

    // MARK: - a picture changed by his words (the chat's image viewer)

    /// يفك "data:image/png;base64,XXXX" (أو base64 خام) لبايتات الصورة.
    func decodeDataURI(_ s: String) -> Data? {
        if let comma = s.range(of: ",") {
            return Data(base64Encoded: String(s[comma.upperBound...]))
        }
        return Data(base64Encoded: s)
    }

    private struct ImageEdit: Encodable {
        let prompt: String
        let image: String
    }

    private struct ImageURLResponse: Decodable {
        let url: String?
    }

    func editImage(image: Data, prompt: String) async throws -> Data {
        let r: ImageURLResponse = try await fetch("/api/image/edit", method: "POST",
                                                  body: ImageEdit(prompt: prompt, image: image.base64EncodedString()))
        guard let url = r.url, let data = decodeDataURI(url) else {
            throw APIError(message: L10nErrors.s("imageEditFailed"))
        }
        return data
    }
}
