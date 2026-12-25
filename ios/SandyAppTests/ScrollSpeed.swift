import SwiftUI
import XCTest
@testable import SandyApp

/// How much of each frame the main thread spends while a long screen scrolls, with made-up data
/// from a stubbed server: the simulator has no account. The work is the thread's own CPU time, not
/// the clock, so a busy Mac bends it little; the simulator draws at sixty a second and has no
/// phone's graphics chip, so these numbers compare two versions of the app, they are not a phone's.
/// Runs only when asked, for the gate's speed level (`scripts/gate`, `app: scrolling`), with
/// `TEST_RUNNER_SANDY_SCROLL=1 scripts/run_ios_tests.sh -only-testing:SandyAppTests/ScrollSpeed`.
@MainActor
final class ScrollSpeed: XCTestCase {
    override func setUpWithError() throws {
        guard ProcessInfo.processInfo.environment["SANDY_SCROLL"] != nil else {
            throw XCTSkip("measured only when SANDY_SCROLL is set")
        }
    }

    override func tearDown() {
        StubNetwork.uninstall()
        super.tearDown()
    }

    func testChat() async throws {
        try await measure("chat") { DeepLinkRouter.shared.ask(.chat) }
    }

    func testLife() async throws {
        try await measure("life") { SpotlightRouter.shared.pendingTab = .life }
    }

    func testToday() async throws {
        try await measure("today") {}
    }

    /// The whole app at its tabs, `open` bringing the one to measure; its longest scroll view goes
    /// end to end and back, twice, a fast flick's distance a frame.
    private func measure(_ name: String, open: () -> Void) async throws {
        StubNetwork.install(ScrollData.answer)
        LanguageManager.shared.setLang(.ar)
        let state = AppState()
        state.serverFeatures = ServerFeatures(on: ["people", "tables", "boards", "hub"])
        let root = MainTabView()
            .environmentObject(state)
            .environmentObject(LanguageManager.shared)
            .environment(\.layoutDirection, .rightToLeft)
            .environment(\.locale, AppLocale.locale(for: .ar))
            .preferredColorScheme(.dark)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.rootViewController = UIHostingController(rootView: root)
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        try await Task.sleep(for: .seconds(2))
        open()
        try await Task.sleep(for: .seconds(4))

        let still = await ScrollRun(nil).go(frames: 120)
        let list = try XCTUnwrap(Self.longest(in: window), "no list on \(name) to scroll")
        let first = await ScrollRun(list).go()
        let again = await ScrollRun(list).go()
        XCTAssertGreaterThan(first.frames, 100, "\(name) is too short to say anything")
        // Read by scripts/gate/speed.py (`scroll_numbers`).
        print("SCROLL \(name) still_ms=\(still.mean) first_ms=\(first.mean) first_p95_ms=\(first.p95) "
              + "again_ms=\(again.mean) again_p95_ms=\(again.p95) worst_ms=\(first.worst) "
              + "over_8ms=\(first.over) frames=\(first.frames)")
    }

    /// The scroll view with the most to scroll up and down among those on screen.
    private static func longest(in view: UIView) -> UIScrollView? {
        var found: UIScrollView?
        func look(_ v: UIView) {
            guard !v.isHidden, v.alpha > 0 else { return }
            if let s = v as? UIScrollView, s.window != nil, s.contentSize.height > s.bounds.height,
               s.convert(s.bounds, to: nil).intersects(s.window?.bounds ?? .zero),
               s.contentSize.height > (found?.contentSize.height ?? 0) {
                found = s
            }
            v.subviews.forEach(look)
        }
        look(view)
        return found
    }
}

/// One measurement: `list` moved a step each frame, to the far end and back, and the main
/// thread's CPU time between one frame and the next. With no list, the screen left still.
@MainActor
private final class ScrollRun: NSObject {
    struct Took {
        let mean: Double, p95: Double, worst: Double
        /// Frames whose work is over the 8.3 ms a phone at 120 a second has.
        let over: Int
        let frames: Int
    }

    /// Points a frame: about 2,400 a second at the simulator's sixty.
    private static let step: CGFloat = 40
    private let list: UIScrollView?
    private var up: Bool
    private var turned = false
    private var last: UInt64 = 0
    private var took: [Double] = []
    private var limit = 0
    private var done: CheckedContinuation<Void, Never>?

    init(_ list: UIScrollView?) {
        self.list = list
        // From the end it is nearer to: the chat opens at its last line.
        up = list.map { $0.contentOffset.y > ($0.contentSize.height - $0.bounds.height) / 2 } ?? false
    }

    func go(frames: Int = 1200) async -> Took {
        limit = frames
        let link = CADisplayLink(target: self, selector: #selector(tick))
        await withCheckedContinuation { next in
            done = next
            link.add(to: .main, forMode: .common)
        }
        link.invalidate()
        let sorted = took.sorted()
        func at(_ share: Double) -> Double {
            sorted.isEmpty ? 0 : sorted[min(sorted.count - 1, Int(Double(sorted.count) * share))]
        }
        func round2(_ v: Double) -> Double { (v * 100).rounded() / 100 }
        return Took(mean: round2(took.reduce(0, +) / Double(max(took.count, 1))), p95: round2(at(0.95)),
                    worst: round2(sorted.last ?? 0), over: took.filter { $0 > 8.3 }.count, frames: took.count)
    }

    @objc private func tick() {
        let now = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
        if last > 0 { took.append(Double(now - last) / 1_000_000) }
        last = now
        guard took.count < limit, move() else {
            done?.resume()
            done = nil
            return
        }
    }

    /// The next step; false once it has been to the far end and back.
    private func move() -> Bool {
        guard let list else { return true }
        let top = -list.adjustedContentInset.top
        let bottom = max(top, list.contentSize.height + list.adjustedContentInset.bottom - list.bounds.height)
        let to = min(max(list.contentOffset.y + (up ? -Self.step : Self.step), top), bottom)
        list.contentOffset.y = to
        guard to == (up ? top : bottom) else { return true }
        if turned { return false }
        turned = true
        up.toggle()
        return true
    }
}

/// A busy account, made up: a long conversation with every kind of reply and photos in it, a full
/// page of the log, long lists.
private enum ScrollData {
    static func answer(_ request: URLRequest) -> (status: Int, body: Data) {
        let url = request.url
        let path = url?.path ?? ""
        let list = URLComponents(url: url ?? URL(fileURLWithPath: "/"), resolvingAgainstBaseURL: false)?
            .queryItems?.first { $0.name == "list" }?.value ?? ""
        if path.hasPrefix("/api/attachments/") { return (200, photo) }
        let body: [String: Any]
        switch path {
        case "/api/kinds": return (200, Data(ScreenSnapshots.kinds.utf8))
        case "/api/conversations":
            body = ["items": [["id": "c1", "title": "x", "updated_at": at(minutes: 0)]]]
        case "/api/conversations/c1": body = ["messages": lines]
        case "/api/stats": body = ["spent": 240, "budget": 300, "by_category": ["food": 160, "transport": 80]]
        case "/api/entries": body = ["items": log]
        case "/api/items": body = ["items": items(list)]
        case "/api/people": body = ["max": 300, "people": (0..<12).map { ["id": "p\($0)", "name": "سارة \($0)"] }]
        case "/api/tables":
            body = ["tables": (0..<6).map { ["id": "t\($0)", "name": "جدول \($0)", "fields": [String](), "rows": 9,
                                             "rev": 1, "version": 1] as [String: Any] }]
        default: body = [:]
        }
        return (200, (try? JSONSerialization.data(withJSONObject: body)) ?? Data("{}".utf8))
    }

    private static func at(minutes: Int) -> String {
        ISO8601DateFormatter().string(from: Date().addingTimeInterval(Double(minutes) * 60))
    }

    private static let replies = [
        "تمام، ضفتها عالقائمة وذكّرتك فيها بكرا الساعة تسعة. إذا بدك وقت تاني احكيلي وبغيّره.",
        """
        ## خطة الأسبوع
        هاي **أهم الأشياء** اللي عندك، ورتبتهم حسب الوقت:

        1. ادفع فاتورة الكهربا قبل *الخميس*
        2. احجز موعد السيارة من https://example.com/book
        3. راجع `config.json` قبل ما ترفعه

        > لا تنسى إنه الخميس عطلة، فالأحسن تخلّص قبلها.
        """,
        """
        | المنتج | السعر | التقييم |
        |---|---|---|
        | سماعة أولى | 120 | 4.5 |
        | سماعة تانية | 95 | 4.1 |
        | سماعة تالتة | 210 | 4.8 |

        **الأحسن** بالنسبة لسعرها هي التانية، والمصدر [هون](https://example.com/review).
        """,
        """
        هاد الكود:

        ```python
        def total(rows):
            # adds the amounts of a month
            return sum(row["amount"] for row in rows if row["kind"] == "expense")
        ```

        - بيجمع المصاريف بس
        - بيتجاهل الملاحظات
        - بيرجّع صفر إذا ما في إشي
        """,
    ]

    /// Sixty questions and their replies; a photo with one question in six.
    private static let lines: [[String: Any]] = (0..<60).flatMap { i -> [[String: Any]] in
        var asked: [String: Any] = ["seq": i * 2, "role": "user", "text": "سؤال رقم \(i): شو لازم أعمل اليوم؟"]
        if i % 6 == 0 { asked["attachments"] = [["id": "a\(i)", "kind": "image", "name": "photo.jpg"]] }
        return [asked, ["seq": i * 2 + 1, "role": "sandy", "text": replies[i % replies.count] + "\n\nرد \(i)"]]
    }

    private static let log: [[String: Any]] = (0..<200).map { i in
        var row: [String: Any] = ["id": "e\(i)", "kind": i % 3 == 0 ? "expense" : "note",
                                  "text": "إشي صار رقم \(i) وكتبته هون", "at": at(minutes: -i * 300)]
        if i % 3 == 0 { row["data"] = ["amount": 12.5 + Double(i), "category": "food"] }
        return row
    }

    private static func items(_ list: String) -> [[String: Any]] {
        (0..<60).map { i in
            var row: [String: Any] = ["id": "\(list)\(i)", "list": list, "text": "غرض رقم \(i)", "done": false]
            if list == "tasks", i % 2 == 0 { row["due"] = at(minutes: i * 7) }
            return row
        }
    }

    /// As the chat's own photos are kept: 1600 pixels on the long side, a JPEG.
    private static let photo: Data = {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let size = CGSize(width: 1600, height: 1200)
        return UIGraphicsImageRenderer(size: size, format: format).jpegData(withCompressionQuality: 0.8) { ctx in
            for i in 0..<1200 {
                UIColor(hue: CGFloat(i % 97) / 97, saturation: 0.7, brightness: 0.9, alpha: 1).setFill()
                ctx.fill(CGRect(x: (i * 131) % 1600, y: (i * 71) % 1200, width: 90, height: 70))
            }
        }
    }()
}
