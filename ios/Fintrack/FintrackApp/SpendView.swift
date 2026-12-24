import Charts
import SwiftUI

struct SpendView: View {
    @Environment(AppStore.self) private var store
    @Binding var showSettings: Bool
    @State private var newCategoryMerchant: String? = nil
    @State private var newCategoryName: String = ""

    var body: some View {
        @Bindable var bindableStore = store
        NavigationStack {
            List {
                // Month picker & headline
                if !store.availableMonths.isEmpty {
                    Section {
                        Picker("Month", selection: $bindableStore.selectedMonth) {
                            ForEach(store.availableMonths, id: \.self) { m in
                                Text(MoneyFormatter.formatMonth(m)).tag(m)
                            }
                        }

                        if let cur = store.cashflow.first(where: { $0.month == store.selectedMonth }) {
                            HStack(spacing: 12) {
                                MetricColumn(label: "Income", value: MoneyFormatter.format(cur.incomeCents), color: .green)
                                MetricColumn(label: "Spending", value: MoneyFormatter.format(cur.spendingCents), color: .primary)
                                MetricColumn(
                                    label: "Saved",
                                    value: cur.savingsRate.map { "\(Int(($0 * 100).rounded()))%" } ?? "—",
                                    color: cur.netCents >= 0 ? .blue : .red
                                )
                            }
                            .padding(.vertical, 4)
                        }
                    }
                }

                // Income vs Spending bar chart
                if !store.cashflow.isEmpty {
                    Section("Monthly Cash Flow") {
                        Chart(store.cashflow.suffix(6)) { m in
                            BarMark(
                                x: .value("Month", shortMonth(m.month)),
                                y: .value("Amount", Double(m.incomeCents) / 100.0)
                            )
                            .foregroundStyle(Color.green.opacity(0.75))
                            .position(by: .value("Type", "Income"))

                            BarMark(
                                x: .value("Month", shortMonth(m.month)),
                                y: .value("Amount", Double(m.spendingCents) / 100.0)
                            )
                            .foregroundStyle(Color.orange.opacity(0.85))
                            .position(by: .value("Type", "Spending"))
                        }
                        .chartYAxis {
                            AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { value in
                                AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5, dash: [3]))
                                AxisValueLabel {
                                    if let v = value.as(Double.self) {
                                        Text(MoneyFormatter.formatCompact(Int64(v * 100)))
                                            .font(.caption2)
                                    }
                                }
                            }
                        }
                        .frame(height: 165)
                        .padding(.vertical, 6)
                    }
                }

                // Uncategorized quick triage
                if !store.uncategorizedMerchants.isEmpty {
                    Section("Needs Category") {
                        Button {
                            store.autoCategorizeWithAI()
                        } label: {
                            HStack {
                                if store.isAutoCategorizing {
                                    ProgressView()
                                        .controlSize(.small)
                                } else {
                                    Image(systemName: "sparkles")
                                }
                                Text(store.isAutoCategorizing ? "Categorizing…" : "Auto-categorize \(store.uncategorizedMerchants.count) merchants with AI")
                            }
                        }
                        .disabled(store.isAutoCategorizing)

                        ForEach(store.uncategorizedMerchants) { m in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(m.merchant.capitalized)
                                        .font(.subheadline.weight(.medium))
                                    Text("\(m.count) tx • \(MoneyFormatter.format(m.cents))")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Menu("Assign") {
                                    ForEach(store.pickerCategories, id: \.self) { cat in
                                        Button(cat) {
                                            store.recategorizeMerchant(m.merchant, to: cat)
                                        }
                                    }
                                    Divider()
                                    Button("New Category…") {
                                        newCategoryName = ""
                                        newCategoryMerchant = m.merchant
                                    }
                                }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                            }
                        }
                    }
                }

                // Spending by category with drill-down
                Section("Spending by Category") {
                    if store.categories.isEmpty {
                        Text("No spending recorded for this month.")
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.categories) { cat in
                            NavigationLink {
                                CategoryTransactionsView(category: cat.category)
                                    .environment(store)
                            } label: {
                                VStack(alignment: .leading, spacing: 6) {
                                    HStack {
                                        Text(cat.category)
                                            .font(.subheadline.weight(.medium))
                                        Spacer()
                                        Text(MoneyFormatter.format(cat.cents))
                                            .font(.subheadline.weight(.semibold))
                                        Text("\(Int((cat.share * 100).rounded()))%")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .frame(width: 34, alignment: .trailing)
                                    }
                                    GeometryReader { geo in
                                        ZStack(alignment: .leading) {
                                            Capsule().fill(Color.secondary.opacity(0.15))
                                            Capsule()
                                                .fill(cat.category == "Uncategorized" ? Color.orange : Color.accentColor)
                                                .frame(width: max(4, geo.size.width * min(1.0, max(0.0, cat.share))))
                                        }
                                    }
                                    .frame(height: 6)
                                }
                                .padding(.vertical, 3)
                            }
                        }
                    }
                }

                // Recurring charges
                if !store.recurring.isEmpty {
                    Section("Recurring & Subscriptions") {
                        ForEach(store.recurring) { rec in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(rec.merchant.capitalized)
                                        .font(.subheadline.weight(.medium))
                                    Text("Every ~\(rec.cadenceDays)d • Last \(rec.lastDate)")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: 2) {
                                    Text(MoneyFormatter.format(rec.typicalCents))
                                        .font(.subheadline.weight(.semibold))
                                    Text("\(MoneyFormatter.formatCompact(rec.annualCents))/yr")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Spend")
            .alert("New Category", isPresented: Binding(
                get: { newCategoryMerchant != nil },
                set: { if !$0 { newCategoryMerchant = nil } }
            )) {
                TextField("Category name", text: $newCategoryName)
                Button("Add") {
                    if let merchant = newCategoryMerchant {
                        store.addCategory(newCategoryName, assigning: merchant)
                    }
                    newCategoryMerchant = nil
                }
                Button("Cancel", role: .cancel) { newCategoryMerchant = nil }
            } message: {
                Text("Create a category and assign this merchant to it.")
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
        }
    }

    private func shortMonth(_ yyyyMM: String) -> String {
        let parts = yyyyMM.split(separator: "-")
        guard parts.count == 2, let m = Int(parts[1]), (1...12).contains(m) else { return yyyyMM }
        let names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return names[m - 1]
    }
}

private struct MetricColumn: View {
    let label: String
    let value: String
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.subheadline.weight(.semibold)).foregroundStyle(color)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct CategoryTransactionsView: View {
    @Environment(AppStore.self) private var store
    let category: String

    var body: some View {
        let txs = store.transactions(forCategory: category)
        List(txs) { tx in
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text(tx.description)
                        .font(.subheadline.weight(.medium))
                        .lineLimit(2)
                    Text("\(tx.date) • \(tx.accountName)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 4) {
                    Text(MoneyFormatter.format(tx.amountCents))
                        .font(.subheadline.weight(.semibold))
                    Menu("Change") {
                        ForEach(store.pickerCategories, id: \.self) { cat in
                            Button(cat) {
                                store.recategorizeMerchant(tx.merchant, to: cat)
                            }
                        }
                    }
                    .font(.caption)
                }
            }
            .padding(.vertical, 2)
        }
        .navigationTitle(category)
    }
}
