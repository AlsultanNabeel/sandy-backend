import SwiftUI

/// A code of six digits, each in its own box, the next one waiting with a brighter edge. One real
/// field lies under the boxes, so a code from Messages fills it and the keyboard's digits, Arabic or
/// not, are the same digits.
struct CodeField: View {
    static let length = 6

    let label: String
    @Binding var code: String
    @FocusState private var focused: Bool

    var body: some View {
        let digits = Array(code)
        HStack(spacing: Theme.Spacing.sm) {
            ForEach(0..<Self.length, id: \.self) { i in
                let shape = RoundedRectangle(cornerRadius: Theme.Corner.tile, style: .continuous)
                Text(verbatim: i < digits.count ? String(digits[i]) : "")
                    .font(Theme.Typography.heading)
                    .foregroundColor(Theme.Colors.eye)
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .background(shape.fill(Theme.Colors.surface1))
                    .overlay(shape.stroke(i == digits.count && focused ? Theme.Colors.rim : Theme.Colors.line,
                                          lineWidth: 1))
            }
        }
        .environment(\.layoutDirection, .leftToRight)
        .accessibilityHidden(true)
        .overlay {
            TextField("", text: $code)
                .keyboardType(.numberPad)
                .textContentType(.oneTimeCode)
                .focused($focused)
                .foregroundColor(.clear)
                .tint(.clear)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
                .accessibilityLabel(label)
        }
        .onTapGesture { focused = true }
        .onAppear { focused = true }
        .onChange(of: code) { _, typed in
            let clean = Self.digits(typed)
            if clean != typed { code = clean }
        }
    }

    /// The digits of what was typed, as Latin ones, six at most.
    static func digits(_ typed: String) -> String {
        String(Digits.latin(typed).filter { $0.isASCII && $0.isNumber }.prefix(length))
    }
}
