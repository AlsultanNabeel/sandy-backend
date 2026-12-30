import SwiftUI
import XCTest
@testable import SandyApp

/// The same screen in each dialect, and the first run's question.
extension ScreenSnapshots {
    func testDialects() async throws {
        defer { LanguageManager.shared.setDialect(.palestinian) }
        for dialect in Dialect.allCases {
            LanguageManager.shared.setLang(.ar)
            LanguageManager.shared.setDialect(dialect)
            StubNetwork.install(Self.todayAnswers(.ar, empty: true))
            try await snap("dialect-\(dialect.rawValue)-today", .ar, wait: 4, NavigationStack { TodayView() })
            try await snap("dialect-\(dialect.rawValue)-ask", .ar,
                           StagePage(mood: "listening", title: LanguageManager.shared.s("onboarding.dialectTitle"),
                                     line: LanguageManager.shared.s("onboarding.dialectBody")) {
                               VStack(spacing: Theme.Spacing.sm) { DialectRows(picked: dialect) { _ in } }
                           })
        }
    }
}
