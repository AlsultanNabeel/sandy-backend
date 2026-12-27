import SwiftUI

/// What an expense keeps of the receipt it was read from: what was bought, with the tax and the
/// discount. Nil for an expense with none of it.
struct ReceiptDetails: Equatable {
    struct Line: Equatable {
        /// As printed; empty when it could not be read.
        let name: String
        /// How many or how much, when it is not one piece.
        let quantity: Double?
        /// g, kg, ml or l for what is sold by weight or volume; nil by the piece.
        var unit: String?
        /// The whole line's price; nil when it could not be read.
        let price: Double?
    }

    static let units = ["g", "kg", "ml", "l"]

    let lines: [Line]
    /// What of the total the lines do not show; nil when they add up to it.
    let rest: Double?
    let tax: Double?
    let discount: Double?

    init?(_ entry: LogEntry) {
        guard entry.kind == "expense", let data = entry.data else { return nil }
        var read: [Line] = []
        if case .array(let rows)? = data["lines"] {
            read = rows.compactMap { row in
                guard case .object(let line) = row else { return nil }
                var name = "", unit: String?
                if case .string(let printed)? = line["name"] { name = printed }
                if case .string(let sold)? = line["unit"], Self.units.contains(sold) { unit = sold }
                let quantity = line["qty"]?.number, price = line["price"]?.number
                if name.isEmpty && price == nil { return nil }
                return Line(name: name, quantity: unit == nil && quantity == 1 ? nil : quantity, unit: unit,
                            price: price)
            }
        }
        lines = read
        rest = read.isEmpty ? nil : data["lines_rest"]?.number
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
                row(line.name.isEmpty ? lang.s("blocks.receipt.unnamed") : line.name,
                    quantity: line.quantity.map { said($0, line.unit) }, amount: line.price,
                    quiet: line.name.isEmpty)
            }
            if let rest = receipt.rest { row(lang.s("blocks.receipt.rest"), amount: rest, quiet: true) }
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

    /// «×3» for pieces, «390 غرام» for what is weighed.
    private func said(_ quantity: Double, _ unit: String?) -> String {
        let number = AppLocale.number(quantity, maxFraction: 3)
        return unit.map { String(format: lang.s("blocks.receipt.unit." + $0), number) } ?? "×" + number
    }

    private func row(_ name: String, quantity: String? = nil, amount: Double?, quiet: Bool = false) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.sm) {
            Text(name)
                .foregroundColor(quiet ? Theme.Colors.secondaryText : Theme.Colors.primaryText)
                .fixedSize(horizontal: false, vertical: true)
            if let quantity {
                Text(quantity)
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
