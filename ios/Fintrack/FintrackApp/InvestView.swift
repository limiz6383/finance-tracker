import Charts
import SwiftUI

struct InvestView: View {
    @Environment(AppStore.self) private var store
    @Binding var showSettings: Bool
    @State private var showGoalsSheet = false

    var body: some View {
        NavigationStack {
            List {
                // Portfolio total card
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Portfolio Value")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                        Text(MoneyFormatter.format(store.portfolio.totalCents))
                            .font(.system(size: 32, weight: .bold, design: .rounded))
                        if store.portfolio.totalCostBasisCents > 0 {
                            // Compare value vs cost only over positions that actually report a cost basis;
                            // cash and basis-less holdings would otherwise count their full value as profit.
                            let coveredValue = store.portfolio.holdings
                                .filter { $0.costBasisCents != nil }
                                .reduce(Int64(0)) { $0 + $1.valueCents }
                            let gain = coveredValue - store.portfolio.totalCostBasisCents
                            let pct = Double(gain) / Double(store.portfolio.totalCostBasisCents) * 100.0
                            Text("Unrealized: \(MoneyFormatter.format(gain, showSign: true)) (\(String(format: "%+.1f%%", pct)))")
                                .font(.caption.weight(.medium))
                                .foregroundStyle(gain >= 0 ? .green : .red)
                        }
                    }
                    .padding(.vertical, 4)
                }

                // Investments over time
                if store.netWorthHistory.count >= 2 {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(alignment: .firstTextBaseline) {
                                Text("Investments Over Time")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                Spacer()
                                if let first = store.netWorthHistory.first,
                                   let last = store.netWorthHistory.last {
                                    let delta = last.investmentsCents - first.investmentsCents
                                    Text(MoneyFormatter.format(delta, showSign: true))
                                        .font(.caption.weight(.semibold))
                                        .padding(.horizontal, 8)
                                        .padding(.vertical, 4)
                                        .background((delta >= 0 ? Color.green : Color.red).opacity(0.15), in: Capsule())
                                        .foregroundStyle(delta >= 0 ? .green : .red)
                                }
                            }

                            Chart(store.netWorthHistory) { point in
                                AreaMark(
                                    x: .value("Date", point.date),
                                    y: .value("Investments", Double(point.investmentsCents) / 100.0)
                                )
                                .foregroundStyle(.linearGradient(
                                    colors: [Color.green.opacity(0.25), Color.green.opacity(0.02)],
                                    startPoint: .top,
                                    endPoint: .bottom
                                ))
                                .interpolationMethod(.catmullRom)

                                LineMark(
                                    x: .value("Date", point.date),
                                    y: .value("Investments", Double(point.investmentsCents) / 100.0)
                                )
                                .foregroundStyle(Color.green)
                                .lineStyle(StrokeStyle(lineWidth: 2.5))
                                .interpolationMethod(.catmullRom)
                            }
                            .chartXAxis(.hidden)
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
                            .frame(height: 150)
                        }
                        .padding(.vertical, 4)
                    }
                }

                // Next steps
                if !store.nextSteps.isEmpty {
                    Section("Next Steps") {
                        ForEach(store.nextSteps) { step in
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    Text(step.action.uppercased())
                                        .font(.caption2.weight(.bold))
                                        .padding(.horizontal, 6)
                                        .padding(.vertical, 2)
                                        .background(Color.accentColor.opacity(0.15), in: Capsule())
                                        .foregroundStyle(Color.accentColor)
                                    Text(step.timing)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    Spacer()
                                    if step.status == .done {
                                        Label("Done", systemImage: "checkmark.circle.fill")
                                            .font(.caption.weight(.semibold))
                                            .foregroundStyle(.green)
                                    } else if step.status == .dismissed {
                                        Text("Skipped")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }

                                Text(step.title)
                                    .font(.headline)
                                    .strikethrough(step.status == .done)
                                Text(step.detail)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)

                                DisclosureGroup("Reasoning & Risks") {
                                    VStack(alignment: .leading, spacing: 4) {
                                        ForEach(step.reasoning, id: \.self) { r in
                                            Text("• \(r)").font(.caption)
                                        }
                                        ForEach(step.risks, id: \.self) { rk in
                                            Text("Risk: \(rk)")
                                                .font(.caption)
                                                .foregroundStyle(.orange)
                                        }
                                    }
                                    .padding(.top, 4)
                                }
                                .font(.caption.weight(.medium))

                                HStack(spacing: 10) {
                                    Button(step.status == .done ? "Reopen" : "Mark Done") {
                                        store.setStepStatus(step.id, status: step.status == .done ? .open : .done)
                                    }
                                    .buttonStyle(.bordered)
                                    .controlSize(.small)

                                    if step.status == .open {
                                        Button("Not Now") {
                                            store.setStepStatus(step.id, status: .dismissed)
                                        }
                                        .buttonStyle(.bordered)
                                        .controlSize(.small)
                                        .tint(.secondary)
                                    }
                                }
                            }
                            .padding(.vertical, 4)
                        }
                    }
                }

                // Target allocation drift
                if !store.portfolio.targetDrift.isEmpty {
                    Section {
                        ForEach(store.portfolio.targetDrift) { d in
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(d.symbol)
                                        .font(.subheadline.weight(.bold))
                                    if d.outsideBand {
                                        Text("Outside Band")
                                            .font(.caption2.weight(.semibold))
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(Color.orange.opacity(0.18), in: Capsule())
                                            .foregroundStyle(.orange)
                                    }
                                    Spacer()
                                    Text(String(format: "%.1f%% / %.0f%%", d.actualPct, d.targetPct))
                                        .font(.subheadline)
                                        .foregroundStyle(.secondary)
                                }
                                ProgressView(value: min(d.actualPct, 100), total: max(d.targetPct, d.actualPct, 1))
                                    .tint(d.outsideBand ? .orange : .green)
                                if d.outsideBand {
                                    Text(d.rebalanceCents > 0
                                         ? "Buy \(MoneyFormatter.format(d.rebalanceCents)) to reach target"
                                         : "Trim \(MoneyFormatter.format(-d.rebalanceCents)) to reach target")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .padding(.vertical, 2)
                        }
                    } header: {
                        HStack {
                            Text("Target Allocation (±\(Int(store.portfolio.rebalanceBandPP))pp band)")
                            Spacer()
                            Button("Edit") {
                                showGoalsSheet = true
                            }
                            .font(.caption.weight(.semibold))
                            .textCase(nil)
                        }
                    }
                } else {
                    Section("Target Allocation & Rules") {
                        Button {
                            showGoalsSheet = true
                        } label: {
                            Label("Set Target Allocation & Guardrails", systemImage: "target")
                        }
                    }
                }

                // Holdings
                Section("Holdings") {
                    if store.portfolio.holdings.isEmpty {
                        Text("Import a Fidelity or Schwab positions CSV in Settings to see your holdings.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(store.portfolio.holdings) { h in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 6) {
                                        Text(h.symbol)
                                            .font(.subheadline.weight(.bold))
                                        Text(h.account)
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    if !h.description.isEmpty {
                                        Text(h.description)
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                    }
                                }
                                Spacer()
                                VStack(alignment: .trailing, spacing: 2) {
                                    Text(MoneyFormatter.format(h.valueCents))
                                        .font(.subheadline.weight(.semibold))
                                    if let pct = h.gainLossPct {
                                        Text(String(format: "%+.1f%%", pct * 100))
                                            .font(.caption.weight(.semibold))
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background((pct >= 0 ? Color.green : Color.red).opacity(0.15), in: Capsule())
                                            .foregroundStyle(pct >= 0 ? .green : .red)
                                    }
                                }
                            }
                        }
                    }
                }

                // Signals
                if !store.signals.isEmpty {
                    Section("Rule-Based Signals") {
                        ForEach(store.signals) { s in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(s.title)
                                    .font(.subheadline.weight(.semibold))
                                Text(s.detail)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }

                Section {
                    Text("Informational only — not financial advice. Always verify against your own situation.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Invest")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        Task { await store.refreshPrices() }
                    } label: {
                        if store.isRefreshingPrices {
                            ProgressView()
                        } else {
                            Image(systemName: "arrow.clockwise")
                        }
                    }
                    .disabled(store.isRefreshingPrices || store.portfolio.holdings.isEmpty)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
            .sheet(isPresented: $showGoalsSheet) {
                GoalsSettingsView()
                    .environment(store)
            }
        }
    }
}
