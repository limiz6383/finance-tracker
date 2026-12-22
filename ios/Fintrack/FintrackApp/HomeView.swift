import Charts
import SwiftUI

struct HomeView: View {
    @Environment(AppStore.self) private var store
    @Binding var showSettings: Bool
    @State private var showBalanceSheet = false
    @State private var showImportSheet = false
    @State private var showCoachSheet = false
    @State private var showGoalsSheet = false

    var body: some View {
        NavigationStack {
            List {
                // Financial Coach onboarding prompt
                if !store.hasCompletedGoalOnboarding && !store.dismissedCoachBanner {
                    Section {
                        VStack(alignment: .leading, spacing: 10) {
                            HStack(alignment: .top) {
                                Image(systemName: "sparkles")
                                    .font(.title3)
                                    .foregroundStyle(.tint)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text("Meet your Financial Coach")
                                        .font(.subheadline.weight(.semibold))
                                    Text("Have a 2-minute conversation to figure out your current financial goal, cash buffer, and investing rules.")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button {
                                    store.dismissedCoachBanner = true
                                } label: {
                                    Image(systemName: "xmark")
                                        .font(.caption.weight(.semibold))
                                        .foregroundStyle(.secondary)
                                }
                                .buttonStyle(.plain)
                            }
                            HStack(spacing: 10) {
                                Button {
                                    showCoachSheet = true
                                } label: {
                                    Text("Start Conversation")
                                        .font(.subheadline.weight(.semibold))
                                }
                                .buttonStyle(.borderedProminent)
                                .controlSize(.small)

                                Button("Edit Manually") {
                                    showGoalsSheet = true
                                }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                            }
                        }
                        .padding(.vertical, 4)
                    }
                } else if !store.portfolioConfig.primaryGoal.isEmpty {
                    Section {
                        Button {
                            showGoalsSheet = true
                        } label: {
                            HStack(spacing: 10) {
                                Image(systemName: "target")
                                    .foregroundStyle(.tint)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("Current Goal")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    Text(store.portfolioConfig.primaryGoal)
                                        .font(.subheadline.weight(.medium))
                                        .foregroundStyle(.primary)
                                        .lineLimit(2)
                                }
                                Spacer()
                                Image(systemName: "chevron.right")
                                    .font(.caption)
                                    .foregroundStyle(.tertiary)
                            }
                        }
                    }
                }

                // Demo mode pill
                if store.useDemoData {
                    Section {
                        HStack(spacing: 10) {
                            Image(systemName: "sparkles")
                                .foregroundStyle(.orange)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Viewing Demo Data")
                                    .font(.subheadline.weight(.semibold))
                                Text("Switch to My Data in Settings when you're ready to import your own statements.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }

                // Net worth hero + history chart
                Section {
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(alignment: .firstTextBaseline) {
                            VStack(alignment: .leading, spacing: 4) {
                                Text("Net Worth")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                Text(MoneyFormatter.format(store.netWorth.netWorthCents))
                                    .font(.system(size: 34, weight: .bold, design: .rounded))
                                    .contentTransition(.numericText())
                            }
                            Spacer()
                            if store.netWorthHistory.count >= 2,
                               let first = store.netWorthHistory.first,
                               let last = store.netWorthHistory.last {
                                let delta = last.netWorthCents - first.netWorthCents
                                Text(MoneyFormatter.format(delta, showSign: true))
                                    .font(.caption.weight(.semibold))
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background((delta >= 0 ? Color.green : Color.red).opacity(0.15), in: Capsule())
                                    .foregroundStyle(delta >= 0 ? .green : .red)
                            }
                        }

                        if store.netWorthHistory.count >= 2 {
                            Chart(store.netWorthHistory) { point in
                                AreaMark(
                                    x: .value("Date", point.date),
                                    y: .value("Net Worth", Double(point.netWorthCents) / 100.0)
                                )
                                .foregroundStyle(.linearGradient(
                                    colors: [Color.accentColor.opacity(0.28), Color.accentColor.opacity(0.02)],
                                    startPoint: .top,
                                    endPoint: .bottom
                                ))
                                .interpolationMethod(.catmullRom)

                                LineMark(
                                    x: .value("Date", point.date),
                                    y: .value("Net Worth", Double(point.netWorthCents) / 100.0)
                                )
                                .foregroundStyle(Color.accentColor)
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
                            .frame(height: 130)
                        }

                        HStack(spacing: 12) {
                            SummaryPill(title: "Cash", cents: store.netWorth.cashCents, tint: .blue)
                            SummaryPill(title: "Invested", cents: store.netWorth.investmentsCents, tint: .green)
                            SummaryPill(title: "Debt", cents: store.netWorth.debtCents, tint: .red)
                        }
                    }
                    .padding(.vertical, 6)
                }

                // Quick actions
                Section {
                    HStack(spacing: 12) {
                        Button {
                            showImportSheet = true
                        } label: {
                            Label("Import Statement", systemImage: "square.and.arrow.down")
                                .font(.subheadline.weight(.medium))
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)

                        Button {
                            showBalanceSheet = true
                        } label: {
                            Label("Balances", systemImage: "dollarsign.circle")
                                .font(.subheadline.weight(.medium))
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                    }
                    .listRowInsets(EdgeInsets(top: 8, leading: 12, bottom: 8, trailing: 12))
                }

                // Top Next Steps
                let openSteps = store.nextSteps.filter { $0.status == .open }
                if !openSteps.isEmpty {
                    Section("Your Next Steps") {
                        ForEach(openSteps.prefix(3)) { step in
                            VStack(alignment: .leading, spacing: 6) {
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
                                }
                                Text(step.title)
                                    .font(.headline)
                                Text(step.detail)
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            }
                            .padding(.vertical, 4)
                        }
                    }
                }

                // Insights ("What needs attention")
                if !store.insights.isEmpty {
                    Section("Insights") {
                        ForEach(store.insights) { item in
                            HStack(alignment: .top, spacing: 12) {
                                Image(systemName: iconName(for: item.level))
                                    .foregroundStyle(color(for: item.level))
                                    .font(.body)
                                    .padding(.top, 2)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(item.title)
                                        .font(.subheadline.weight(.semibold))
                                    Text(item.detail)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .padding(.vertical, 2)
                        }
                    }
                }
            }
            .navigationTitle("fintrack")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
            .sheet(isPresented: $showBalanceSheet) {
                BalanceEditorSheet()
                    .environment(store)
            }
            .sheet(isPresented: $showImportSheet) {
                StatementImportSheet()
                    .environment(store)
            }
            .sheet(isPresented: $showCoachSheet) {
                CoachOnboardingView()
                    .environment(store)
            }
            .sheet(isPresented: $showGoalsSheet) {
                GoalsSettingsView()
                    .environment(store)
            }
        }
    }

    private func iconName(for level: Insight.Level) -> String {
        switch level {
        case .good: return "checkmark.circle.fill"
        case .watch: return "exclamationmark.triangle.fill"
        case .note: return "info.circle.fill"
        }
    }

    private func color(for level: Insight.Level) -> Color {
        switch level {
        case .good: return .green
        case .watch: return .orange
        case .note: return .blue
        }
    }
}

private struct SummaryPill: View {
    let title: String
    let cents: Int64
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text(MoneyFormatter.formatCompact(cents))
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(tint)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(tint.opacity(0.09), in: RoundedRectangle(cornerRadius: 10))
    }
}
