import SwiftUI
import XCTest
@testable import SandyApp

/// The same screens in each dialect.
extension ScreenSnapshots {
    func testDialects() async throws {
        defer { LanguageManager.shared.setDialect(.palestinian) }
        for dialect in Dialect.allCases {
            LanguageManager.shared.setLang(.ar)
            LanguageManager.shared.setDialect(dialect)
            StubNetwork.install(Self.todayAnswers(.ar, empty: true))
            try await snap("dialect-\(dialect.rawValue)-today", .ar, wait: 4, NavigationStack { TodayView() })
            try await snap("dialect-\(dialect.rawValue)-everything", .ar, height: 1700,
                           NavigationStack { EverythingView() })
        }
    }
}
