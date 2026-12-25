import SwiftUI

/// What an expense keeps of the receipt it was read from: what was bought, with the tax and the
/// discount. Nil for an expense with none of it.
struct ReceiptDetails: Equatable {
    struct Line: Equatable {
        let name: String
        /// How many, when it is not one (a weight in grams too, as printed).
        let quantity: Double?
        /// The whole line's price; nil when it could not be read.
        let price: Double?
    }

    let lines: [Line]
    let tax: Double?
    let discount: Double?

    init?(_ entry: LogEntry) {
        guard entry.kind == "expense", let data = entry.data else { return nil }
        var read: [Line] = []
        if case .array(let rows)? = data["lines"] {
            read = rows.compactMap { row in
                guard case .object(let line) = row, case .string(let name)? = line["name"], !name.isEmpty
                else { return nil }
                let quantity = line["qty"]?.number
                return Line(name: name, quantity: quantity == 1 ? nil : quantity, price: line["price"]?.number)
            }
        }
        lines = read
        tax = data["tax"]?.number
        discount = data["discount"]?.number
        if lines.isEmpty && tax == nil && discount == nil { return nil }
    }
}

/// The receipt's lines on the expense's card: read only, the expense's own amount is above them.
struct ReceiptLines: View {
    @EnvironmentObject var lang: LanguageManager
    let receipt: ReceiptDetails

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            Text(lang.s("blocks.receipt.title"))
                .font(Theme.Typography.caption)
                .foregroundColor(Theme.Colors.secondaryText)
                .accessibilityAddTraits(.isHeader)
            ForEach(Array(receipt.lines.enumerated()), id: \.offset) { _, line in
                row(line.name, quantity: line.quantity, amount: line.price)
            }
            if receipt.tax != nil || receipt.discount != nil {
                Rectangle().fill(Theme.Colors.hairline).frame(height: 1).accessibilityHidden(true)
            }
            if let tax = receipt.tax { row(lang.s("blocks.receipt.tax"), amount: tax, quiet: true) }
            if let discount = receipt.discount {
                row(lang.s("blocks.receipt.discount"), amount: discount, quiet: true)
            }
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Theme.Colors.surface))
    }

    private func row(_ name: String, quantity: Double? = nil, amount: Double?, quiet: Bool = false) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
            Text(name)
                .foregroundColor(quiet ? Theme.Colors.secondaryText : Theme.Colors.primaryText)
                .fixedSize(horizontal: false, vertical: true)
            if let quantity {
                Text("×" + AppLocale.number(quantity, maxFraction: 3))
                    .foregroundColor(Theme.Colors.tertiaryText)
            }
            Spacer(minLength: Theme.Spacing.sm)
            Text(amount.map { AppLocale.number($0, maxFraction: 3) } ?? "—")
                .foregroundColor(quiet ? Theme.Colors.secondaryText : Theme.Colors.primaryText)
        }
        .font(Theme.Typography.callout.monospacedDigit())
        .accessibilityElement(children: .combine)
    }
}
