import SwiftUI
import XCTest
@testable import SandyApp

extension ScreenSnapshots {
    func testTry() async throws {
        let t = Binding.constant(""), n = Binding.constant("35")
        try await snap("try", .ar, VStack(spacing: 8) {
            Text("a none"); TextField("عادي", text: t).sandyField(); TextField("عادي", text: n).sandyField()
            Text("b trailing"); TextField("عادي", text: t).multilineTextAlignment(.trailing).sandyField()
            TextField("عادي", text: n).multilineTextAlignment(.trailing).sandyField()
        }.padding(24))
        UITextField.appearance().semanticContentAttribute = .forceRightToLeft
        try await snap("try2", .ar, VStack(spacing: 8) {
            Text("c semantic"); TextField("عادي", text: t).sandyField(); TextField("عادي", text: n).sandyField()
            TextField("عادي", text: n).multilineTextAlignment(.center).sandyField()
        }.padding(24))
        UITextField.appearance().semanticContentAttribute = .unspecified
    }
}
