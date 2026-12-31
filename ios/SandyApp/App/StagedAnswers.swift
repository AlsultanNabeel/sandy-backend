#if DEBUG
import Foundation

/// The server for a UI test that walks the app signed in (`SandyAppUITests/WalkTests`): the test
/// hands its answers in the launch environment, and nothing the app asks leaves the simulator. It
/// is not in the app he downloads.
final class StagedAnswers: URLProtocol {
    /// «GET /api/items?list=tasks», or a path without its question, to the body it is answered with.
    private static var answers: [String: String] = [:]
    /// What was added since the launch, by path: the next read of that path holds it too.
    private static var added: [String: [[String: Any]]] = [:]
    private static let lock = NSLock()

    static func begin() {
        guard let given = ProcessInfo.processInfo.environment["SANDY_ANSWERS"],
              let read = try? JSONDecoder().decode([String: String].self, from: Data(given.utf8)) else { return }
        answers = read
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [StagedAnswers.self]
        APIClient.session = URLSession(configuration: config)
        // Signed in as someone made up, before the first screen is chosen.
        Keychain.saveToken("x." + Data(#"{"user_id": "walk"}"#.utf8).base64EncodedString() + ".x")
    }

    override static func canInit(with request: URLRequest) -> Bool { true }
    override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url,
              let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                                             headerFields: ["Content-Type": "application/json"]) else { return }
        let body = Self.lock.withLock { Self.answer(request, url) }
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    private static func answer(_ request: URLRequest, _ url: URL) -> Data {
        let asked = "\(request.httpMethod ?? "GET") \(url.path)"
        let list = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
            .first { $0.name == "list" }?.value
        if asked.hasPrefix("POST"), var row = object(sent(request)), row["text"] != nil {
            row["done"] = false
            row["status"] = "pending"
            added[key(url.path, row["list"] as? String), default: []].append(row)
        }
        // «after POST …»: what the reads answer from then on.
        if let after = answers["after " + asked],
           let now = try? JSONDecoder().decode([String: String].self, from: Data(after.utf8)) {
            answers.merge(now) { _, new in new }
        }
        let body = Data((answers[key(asked, list)] ?? answers[asked] ?? "{}").utf8)
        guard asked.hasPrefix("GET"), let new = added[key(url.path, list)], var kept = object(body) else { return body }
        kept["items"] = (kept["items"] as? [[String: Any]] ?? []) + new
        return (try? JSONSerialization.data(withJSONObject: kept)) ?? body
    }

    private static func key(_ path: String, _ list: String?) -> String {
        list.map { path + "?list=" + $0 } ?? path
    }

    private static func object(_ data: Data) -> [String: Any]? {
        (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    /// A request's body, which a protocol is handed as a stream.
    private static func sent(_ request: URLRequest) -> Data {
        guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
        stream.open()
        defer { stream.close() }
        var out = Data(), piece = [UInt8](repeating: 0, count: 4096)
        while case let read = stream.read(&piece, maxLength: piece.count), read > 0 { out.append(piece, count: read) }
        return out
    }
}
#endif
