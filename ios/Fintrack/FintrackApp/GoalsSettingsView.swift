import SwiftUI

struct GoalsSettingsView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var primaryGoal: String = ""
    @State private var riskTolerance: RiskTolerance = .moderate
    @State private var horizonYears: Int = 15
    @State private var emergencyFundMonths: Double = 6.0
    @State private var investSharePct: Double = 50.0
    @State private var rebalanceBandPP: Double = 5.0
    @State private var singleStockMaxPct: Double = 10.0
    @State private var longTermOnly: Bool = true

    @State private var revisionWhenCoachOpened: Int = 0
    @State private var targetRows: [TargetRow] = []
    @State private var newSymbol: String = ""
    @State private var newTargetPct: String = ""

    @State private var plannedExpenses: [PlannedExpense] = []
    @State private var newExpenseTitle: String = ""
    @State private var newExpenseDate: String = ""
    @State private var newExpenseDollars: String = ""

    @State private var spendingRules: [String] = []
    @State private var newRuleText: String = ""

    @State private var showCoach = false
    @State private var showNotesEditor = false

    private struct TargetRow: Identifiable, Hashable {
        let id = UUID()
        var symbol: String
        var pct: Double
    }

    private var totalTargetPct: Double {
        targetRows.reduce(0) { $0 + $1.pct }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Button {
                        revisionWhenCoachOpened = store.planRevision
                        showCoach = true
                    } label: {
                        HStack(spacing: 12) {
                            Image(systemName: "sparkles.rectangle.stack.fill")
                                .font(.title3)
                                .foregroundStyle(.tint)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Talk to your Financial Coach")
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(.primary)
                                Text("A quick 2-minute conversation to figure out your goals and prefill these settings.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            Image(systemName: "chevron.right")
                                .font(.caption)
                                .foregroundStyle(.tertiary)
                        }
                        .padding(.vertical, 2)
                    }
                }

                Section("Primary Financial Goal") {
                    TextField("e.g. Build long-term index portfolio", text: $primaryGoal, axis: .vertical)
                        .lineLimit(1...3)

                    Picker("Risk Tolerance", selection: $riskTolerance) {
                        ForEach(RiskTolerance.allCases) { risk in
                            Text(risk.displayName).tag(risk)
                        }
                    }
                    Text(riskTolerance.subtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)

                    Stepper("Time Horizon: \(horizonYears) years", value: $horizonYears, in: 1...50)
                }

                Section {
                    Stepper(
                        "Emergency Fund: \(Int(emergencyFundMonths)) months",
                        value: $emergencyFundMonths,
                        in: 1...24,
                        step: 1
                    )

                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text("Invest Share of Monthly Surplus")
                            Spacer()
                            Text("\(Int(investSharePct.rounded()))%")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.tint)
                        }
                        Slider(value: $investSharePct, in: 0...100, step: 5)
                    }
                } header: {
                    Text("Cash Buffer & Monthly Surplus")
                } footer: {
                    Text("fintrack reserves your emergency fund plus upcoming planned expenses before counting cash as investable surplus.")
                }

                Section {
                    ForEach(plannedExpenses) { exp in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(exp.title)
                                    .font(.subheadline.weight(.medium))
                                if !exp.targetDate.isEmpty {
                                    Text(exp.targetDate)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            Text(MoneyFormatter.format(exp.amountCents))
                                .font(.subheadline.weight(.semibold))
                        }
                    }
                    .onDelete { offsets in
                        plannedExpenses.remove(atOffsets: offsets)
                    }

                    VStack(spacing: 8) {
                        TextField("Expense (e.g. Japan trip)", text: $newExpenseTitle)
                        HStack(spacing: 8) {
                            TextField("Date (YYYY-MM)", text: $newExpenseDate)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                            TextField("Amount ($)", text: $newExpenseDollars)
                                .keyboardType(.decimalPad)
                                .multilineTextAlignment(.trailing)
                                .frame(width: 110)
                        }
                        Button {
                            addPlannedExpense()
                        } label: {
                            Label("Add Planned Expense", systemImage: "plus.circle.fill")
                                .font(.subheadline.weight(.medium))
                        }
                        .disabled(newExpenseTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (Double(newExpenseDollars.replacingOccurrences(of: ",", with: "")) ?? 0) <= 0)
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("Upcoming Planned Expenses")
                } footer: {
                    Text("Expenses within the next 12 months are automatically set aside in your cash reserve.")
                }

                Section {
                    ForEach(targetRows) { row in
                        HStack {
                            Text(row.symbol)
                                .font(.subheadline.weight(.bold))
                            Spacer()
                            Text("\(Int(row.pct.rounded()))%")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.secondary)
                        }
                    }
                    .onDelete { offsets in
                        targetRows.remove(atOffsets: offsets)
                    }

                    if !targetRows.isEmpty {
                        HStack {
                            Text("Total Allocation")
                                .font(.caption.weight(.medium))
                            Spacer()
                            Text("\(Int(totalTargetPct.rounded()))%")
                                .font(.caption.weight(.bold))
                                .foregroundStyle(abs(totalTargetPct - 100.0) < 0.5 ? .green : .orange)
                        }
                    }

                    HStack(spacing: 8) {
                        TextField("Ticker (e.g. VTI)", text: $newSymbol)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                        TextField("%", text: $newTargetPct)
                            .keyboardType(.decimalPad)
                            .multilineTextAlignment(.trailing)
                            .frame(width: 64)
                        Button("Add") {
                            addTargetRow()
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(newSymbol.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (Double(newTargetPct) ?? 0) <= 0)
                    }
                } header: {
                    Text("Target Portfolio Allocation")
                } footer: {
                    Text("Used by the Invest tab to track drift and suggest what to buy next with new cash.")
                }

                Section("Portfolio Guardrails") {
                    Stepper(
                        "Rebalance Band: ±\(Int(rebalanceBandPP))pp",
                        value: $rebalanceBandPP,
                        in: 1...20,
                        step: 1
                    )
                    Stepper(
                        "Single-Stock Cap: \(Int(singleStockMaxPct))%",
                        value: $singleStockMaxPct,
                        in: 5...50,
                        step: 5
                    )
                    Toggle("Long-Term Gains Only (>1 yr)", isOn: $longTermOnly)
                }

                Section("Personal Spending & Investing Rules") {
                    ForEach(Array(spendingRules.enumerated()), id: \.offset) { _, rule in
                        Text(rule)
                            .font(.subheadline)
                    }
                    .onDelete { offsets in
                        spendingRules.remove(atOffsets: offsets)
                    }

                    HStack(spacing: 8) {
                        TextField("e.g. Wait 48h on purchases > $200", text: $newRuleText)
                        Button("Add") {
                            let trimmed = newRuleText.trimmingCharacters(in: .whitespacesAndNewlines)
                            if !trimmed.isEmpty {
                                spendingRules.append(trimmed)
                                newRuleText = ""
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(newRuleText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }

                Section("Free-Form Context (me.md)") {
                    Button {
                        showNotesEditor = true
                    } label: {
                        Label("Edit Personal Notes (me.md)", systemImage: "note.text")
                    }
                }
            }
            .navigationTitle("Goals & Rules")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Save") {
                        saveChanges()
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
            .onAppear {
                loadFromStore()
            }
            .sheet(isPresented: $showCoach, onDismiss: {
                // Reload only if the coach actually saved a plan — otherwise this would
                // discard the user's unsaved form edits just for opening and closing it.
                if store.planRevision != revisionWhenCoachOpened {
                    loadFromStore()
                }
            }) {
                CoachOnboardingView()
                    .environment(store)
            }
            .sheet(isPresented: $showNotesEditor) {
                NotesEditorSheet()
                    .environment(store)
            }
        }
    }

    private func loadFromStore() {
        let cfg = store.portfolioConfig
        primaryGoal = cfg.primaryGoal
        riskTolerance = cfg.riskTolerance
        horizonYears = cfg.horizonYears
        emergencyFundMonths = cfg.emergencyFundMonths
        investSharePct = (cfg.investShareOfSurplus * 100.0).rounded()
        rebalanceBandPP = cfg.rebalanceBandPP
        singleStockMaxPct = cfg.singleStockMaxPct
        longTermOnly = cfg.longTermOnly
        targetRows = cfg.targets
            .sorted { $0.value > $1.value }
            .map { TargetRow(symbol: $0.key, pct: $0.value) }
        plannedExpenses = cfg.plannedExpenses
        spendingRules = cfg.spendingRules
    }

    private func addTargetRow() {
        let sym = newSymbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !sym.isEmpty, let pct = Double(newTargetPct), pct > 0 else { return }
        if let idx = targetRows.firstIndex(where: { $0.symbol == sym }) {
            targetRows[idx].pct = pct
        } else {
            targetRows.append(TargetRow(symbol: sym, pct: pct))
        }
        newSymbol = ""
        newTargetPct = ""
    }

    private func addPlannedExpense() {
        let title = newExpenseTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        let cleanedAmount = newExpenseDollars.replacingOccurrences(of: ",", with: "").replacingOccurrences(of: "$", with: "")
        guard !title.isEmpty, let dollars = Double(cleanedAmount), dollars > 0 else { return }
        let exp = PlannedExpense(
            title: title,
            targetDate: newExpenseDate.trimmingCharacters(in: .whitespacesAndNewlines),
            amountCents: Int64((dollars * 100.0).rounded())
        )
        plannedExpenses.append(exp)
        newExpenseTitle = ""
        newExpenseDate = ""
        newExpenseDollars = ""
    }

    private func saveChanges() {
        var updated = store.portfolioConfig
        updated.primaryGoal = primaryGoal.trimmingCharacters(in: .whitespacesAndNewlines)
        updated.riskTolerance = riskTolerance
        updated.horizonYears = horizonYears
        updated.emergencyFundMonths = emergencyFundMonths
        updated.investShareOfSurplus = max(0, min(1, investSharePct / 100.0))
        updated.rebalanceBandPP = rebalanceBandPP
        updated.singleStockMaxPct = singleStockMaxPct
        updated.longTermOnly = longTermOnly
        updated.targets = Dictionary(uniqueKeysWithValues: targetRows.map { ($0.symbol.uppercased(), $0.pct) })
        updated.plannedExpenses = plannedExpenses
        updated.spendingRules = spendingRules
        store.updatePortfolioConfig(updated)
    }
}
