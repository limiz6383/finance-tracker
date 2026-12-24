import Foundation

public enum PortfolioEngine {
    public static func analyze(holdings: [Holding], config: PortfolioConfig) -> PortfolioSummary {
        let totalCents = holdings.reduce(Int64(0)) { $0 + $1.valueCents }
        let totalCostBasis = holdings.compactMap(\.costBasisCents).reduce(Int64(0), +)

        // Aggregate by symbol for drift
        var bySymbol: [String: Int64] = [:]
        for h in holdings {
            bySymbol[h.symbol.uppercased(), default: 0] += h.valueCents
        }

        // Asset class mix
        var byClass: [String: Int64] = [:]
        for h in holdings {
            let cls = config.assetClasses[h.symbol.uppercased()] ?? (h.symbol == "CASH" ? "Cash" : "Other")
            byClass[cls, default: 0] += h.valueCents
        }
        let denom = Double(max(totalCents, 1))
        let assetMix = byClass
            .map { (name: $0.key, cents: $0.value, pct: Double($0.value) / denom * 100.0) }
            .sorted { $0.cents > $1.cents }

        // Target drift
        // Targets are shares of the whole portfolio. Measuring drift only against already-targeted
        // holdings makes the first purchase jump to 100% and trigger bogus trim advice.
        let driftBase = max(totalCents, 1)

        var drifts: [TargetDrift] = []
        var outside: [String] = []
        for (sym, targetPct) in config.targets.sorted(by: { $0.value > $1.value }) {
            let upper = sym.uppercased()
            let cur = bySymbol[upper] ?? 0
            let actualPct = Double(cur) / Double(driftBase) * 100.0
            let diff = actualPct - targetPct
            let targetCents = Int64((Double(driftBase) * (targetPct / 100.0)).rounded())
            let rebalanceCents = targetCents - cur
            let isOutside = abs(diff) > config.rebalanceBandPP
            if isOutside { outside.append(upper) }
            drifts.append(TargetDrift(
                symbol: upper,
                actualPct: (actualPct * 10).rounded() / 10,
                targetPct: targetPct,
                driftPP: (diff * 10).rounded() / 10,
                rebalanceCents: rebalanceCents,
                outsideBand: isOutside
            ))
        }

        return PortfolioSummary(
            totalCents: totalCents,
            totalCostBasisCents: totalCostBasis,
            holdings: holdings.sorted { $0.valueCents > $1.valueCents },
            assetClassMix: assetMix,
            targetDrift: drifts,
            outsideBand: outside,
            rebalanceBandPP: config.rebalanceBandPP
        )
    }

    /// Rule-based signals matching `fintrack advise --signals` (no AI required).
    public static func computeSignals(
        portfolio: PortfolioSummary,
        netWorth: NetWorthSummary,
        cashflow: [CashflowMonth],
        config: PortfolioConfig
    ) -> [AdvisorSignal] {
        var signals: [AdvisorSignal] = []

        // 1. Cash above emergency fund + upcoming planned expenses
        let complete = cashflow.count > 1 ? Array(cashflow.dropLast().suffix(6)) : cashflow
        let plannedCents = config.upcomingPlannedExpensesCents()
        if !complete.isEmpty {
            let avgSpend = Double(complete.reduce(Int64(0)) { $0 + $1.spendingCents }) / Double(complete.count)
            let emergencyCents = Int64((avgSpend * config.emergencyFundMonths).rounded())
            let reserveCents = emergencyCents + plannedCents
            let surplus = netWorth.cashCents - reserveCents
            let plannedNote = plannedCents > 0
                ? " + \(MoneyFormatter.format(plannedCents)) reserved for upcoming planned expenses"
                : ""
            if surplus > 50_000 { // > $500
                signals.append(AdvisorSignal(
                    id: "cash-surplus",
                    kind: "cash",
                    symbol: nil,
                    title: "\(MoneyFormatter.format(surplus)) cash above \(Int(config.emergencyFundMonths))-month emergency fund\(plannedCents > 0 ? " & planned expenses" : "")",
                    detail: "Cash is \(MoneyFormatter.format(netWorth.cashCents)) vs \(MoneyFormatter.format(emergencyCents)) emergency buffer\(plannedNote).",
                    severity: .good
                ))
            } else if surplus < 0 {
                signals.append(AdvisorSignal(
                    id: "cash-low",
                    kind: "cash",
                    symbol: nil,
                    title: "Cash buffer short by \(MoneyFormatter.format(-surplus))",
                    detail: "Cash is \(MoneyFormatter.format(netWorth.cashCents)) vs \(MoneyFormatter.format(reserveCents)) target (\(Int(config.emergencyFundMonths)) months of spend\(plannedNote)).",
                    severity: .watch
                ))
            }
        }

        // 2. Portfolio drift outside rebalance band
        for d in portfolio.targetDrift where d.outsideBand {
            let direction = d.rebalanceCents > 0 ? "underweight" : "overweight"
            let action = d.rebalanceCents > 0 ? "Buy \(MoneyFormatter.format(d.rebalanceCents))" : "Trim \(MoneyFormatter.format(-d.rebalanceCents))"
            signals.append(AdvisorSignal(
                id: "drift-\(d.symbol)",
                kind: "drift",
                symbol: d.symbol,
                title: "\(d.symbol) is \(direction) (\(String(format: "%.1f", d.actualPct))% vs \(Int(d.targetPct))%)",
                detail: "\(action) to bring \(d.symbol) back to its target allocation.",
                severity: .watch
            ))
        }

        // 3. Single-position concentration & unrealized losses in taxable accounts
        if portfolio.totalCents > 0 {
            for h in portfolio.holdings where h.symbol != "CASH" {
                let weight = Double(h.valueCents) / Double(portfolio.totalCents) * 100.0
                let isTargetETF = config.targets[h.symbol] != nil
                if !isTargetETF && weight > config.singleStockMaxPct {
                    signals.append(AdvisorSignal(
                        id: "conc-\(h.symbol)",
                        kind: "concentration",
                        symbol: h.symbol,
                        title: "\(h.symbol) is \(String(format: "%.1f", weight))% of portfolio",
                        detail: "Above your \(Int(config.singleStockMaxPct))% single-stock cap.",
                        severity: .watch
                    ))
                }
                if let lossPct = h.gainLossPct, let lossCents = h.gainLossCents, lossPct <= -0.15 {
                    signals.append(AdvisorSignal(
                        id: "loss-\(h.symbol)",
                        kind: "drawdown",
                        symbol: h.symbol,
                        title: "\(h.symbol) is down \(Int(abs(lossPct * 100).rounded()))% (\(MoneyFormatter.format(lossCents)))",
                        detail: "Held in \(h.account) (\(h.taxTreatment)). Review thesis before adding or harvesting.",
                        severity: .note
                    ))
                }
            }
        }

        return signals
    }

    public static func buildNextSteps(
        portfolio: PortfolioSummary,
        netWorth: NetWorthSummary,
        cashflow: [CashflowMonth],
        config: PortfolioConfig,
        savedStatuses: [String: NextStep.Status]
    ) -> [NextStep] {
        var steps: [NextStep] = []
        var priority = 1

        // Compute investable cash above emergency fund + upcoming planned expenses
        let complete = cashflow.count > 1 ? Array(cashflow.dropLast().suffix(6)) : cashflow
        let avgSpend = complete.isEmpty ? 0.0 : Double(complete.reduce(Int64(0)) { $0 + $1.spendingCents }) / Double(complete.count)
        let avgNet = complete.isEmpty ? 0.0 : Double(complete.reduce(Int64(0)) { $0 + $1.netCents }) / Double(complete.count)
        let emergencyCents = Int64((avgSpend * config.emergencyFundMonths).rounded())
        let plannedCents = config.upcomingPlannedExpensesCents()
        let reserveCents = emergencyCents + plannedCents
        let investableCash = max(Int64(0), netWorth.cashCents - reserveCents)
        let monthlyInvestBudget = max(Int64(0), Int64((avgNet * max(0, min(1, config.investShareOfSurplus))).rounded()))

        // Underweight target positions -> buy with new cash. The same cash can't be spent twice:
        // allocate it across recommendations in priority order, then fall back to this month's budget.
        var remainingCash = investableCash
        var remainingBudget = monthlyInvestBudget
        for d in portfolio.targetDrift where d.outsideBand && d.rebalanceCents > 5_000 {
            let id = "rebalance-\(d.symbol)"
            // Dismissed steps never happened, so they must not consume cash. Done steps did:
            // the money is spent even though the balance won't reflect it until the next sync,
            // so they still consume cash here or it gets recommended twice.
            let status = savedStatuses[id] ?? .open
            let consumes = status != .dismissed
            let isOpen = status == .open
            // Buys are funded with new cash, which grows the portfolio total: closing the gap
            // exactly takes gap / (1 - targetShare), not the naive pre-deposit gap.
            let targetShare = d.targetPct / 100.0
            // Degenerate targets near 100% amplify the gap enormously; clamp before the
            // Int64 conversion or an extreme config crashes the app on every launch.
            let needCents: Int64
            if targetShare < 1.0 {
                let raw = (Double(d.rebalanceCents) / (1.0 - targetShare)).rounded()
                needCents = raw > 9.0e17 ? Int64(9.0e17) : Int64(max(raw, 0))
            } else {
                needCents = d.rebalanceCents
            }
            let buyCents: Int64
            if remainingCash > 0 {
                buyCents = min(needCents, remainingCash)
                if consumes { remainingCash -= buyCents }
            } else if remainingBudget > 0 {
                buyCents = min(needCents, remainingBudget)
                if consumes { remainingBudget -= buyCents }
            } else if !isOpen {
                buyCents = needCents  // display-only: not consuming anything anyway
            } else {
                continue  // no investable cash and no investing budget left: nothing to buy with
            }
            let surplusHint: String
            if investableCash > 0 {
                let plannedSuffix = plannedCents > 0 ? " and \(MoneyFormatter.format(plannedCents)) in planned expenses" : ""
                surplusHint = "\(MoneyFormatter.format(investableCash)) of cash is above your \(Int(config.emergencyFundMonths))-month emergency fund\(plannedSuffix)."
            } else if monthlyInvestBudget > 0 {
                let pct = Int((config.investShareOfSurplus * 100).rounded())
                surplusHint = "Direct your monthly investable surplus (~\(MoneyFormatter.format(monthlyInvestBudget))/mo at \(pct)% of surplus) to close the gap without selling."
            } else {
                surplusHint = "Use incoming monthly surplus to close the gap without selling."
            }
            steps.append(NextStep(
                id: id,
                priority: priority,
                action: "rebalance",
                symbol: d.symbol,
                title: "Put \(MoneyFormatter.format(buyCents)) into \(d.symbol)",
                detail: "\(d.symbol) is \(String(format: "%.1f", abs(d.driftPP))) points under its \(Int(d.targetPct))% target.",
                timing: "This month, as one purchase",
                reasoning: [
                    "\(d.symbol) is currently \(String(format: "%.1f", d.actualPct))% vs a \(Int(d.targetPct))% target.",
                    surplusHint
                ],
                risks: [
                    "Short-term market drops can happen right after buying; this keeps your target mix rather than timing the market."
                ],
                status: savedStatuses[id] ?? .open
            ))
            priority += 1
        }

        // Concentrated single stocks
        if portfolio.totalCents > 0 {
            for h in portfolio.holdings where h.symbol != "CASH" && config.targets[h.symbol] == nil {
                let weight = Double(h.valueCents) / Double(portfolio.totalCents) * 100.0
                if weight > config.singleStockMaxPct {
                    let id = "watch-\(h.symbol)"
                    steps.append(NextStep(
                        id: id,
                        priority: priority,
                        action: "watch",
                        symbol: h.symbol,
                        title: "Review \(h.symbol) concentration (\(String(format: "%.1f", weight))%)",
                        detail: "Exceeds your \(Int(config.singleStockMaxPct))% single-stock cap.",
                        timing: "Before your next rebalance",
                        reasoning: [
                            "\(h.symbol) is \(MoneyFormatter.format(h.valueCents)) (\(String(format: "%.1f", weight))% of your portfolio).",
                            "Held in \(h.account) (\(h.taxTreatment))."
                        ],
                        risks: [
                            "Selling in a taxable account realizes capital gains; check holding period for long-term tax rates."
                        ],
                        status: savedStatuses[id] ?? .open
                    ))
                    priority += 1
                }
            }
        }

        // Drawdown review
        for h in portfolio.holdings {
            if let pct = h.gainLossPct, pct <= -0.15 {
                let id = "review-\(h.symbol)"
                steps.append(NextStep(
                    id: id,
                    priority: priority,
                    action: "review",
                    symbol: h.symbol,
                    title: "Hold & monitor \(h.symbol) (\(Int(pct * 100))% vs cost basis)",
                    detail: "Down \(MoneyFormatter.format(abs(h.gainLossCents ?? 0))) from cost basis in \(h.account).",
                    timing: "Review quarterly",
                    reasoning: [
                        "Cost basis is \(MoneyFormatter.format(h.costBasisCents ?? 0)) vs current value \(MoneyFormatter.format(h.valueCents)).",
                        "Avoid panic-selling unless the underlying thesis has broken."
                    ],
                    risks: [
                        "A losing position can stay underwater for years; avoid averaging down past your cap."
                    ],
                    status: savedStatuses[id] ?? .open
                ))
                priority += 1
            }
        }

        return steps
    }

    // MARK: - Live Yahoo Finance Price Refresh (no API key)

    public static func fetchLatestPrices(symbols: [String]) async -> [String: Int64] {
        let unique = Array(Set(symbols.map { $0.uppercased() }.filter { !$0.isEmpty && $0 != "CASH" }))
        var prices: [String: Int64] = [:]

        await withTaskGroup(of: (String, Int64?).self) { group in
            for sym in unique {
                group.addTask {
                    let price = await fetchYahooPrice(symbol: sym)
                    return (sym, price)
                }
            }
            for await (sym, price) in group {
                if let price { prices[sym] = price }
            }
        }
        return prices
    }

    private static func fetchYahooPrice(symbol: String) async -> Int64? {
        guard let encoded = symbol.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed),
              let url = URL(string: "https://query1.finance.yahoo.com/v8/finance/chart/\(encoded)?range=5d&interval=1d") else {
            return nil
        }
        var request = URLRequest(url: url)
        request.setValue("Mozilla/5.0", forHTTPHeaderField: "User-Agent")
        request.timeoutInterval = 10
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            return nil
        }
        struct ChartResponse: Decodable {
            struct Chart: Decodable {
                struct Result: Decodable {
                    struct Meta: Decodable { let regularMarketPrice: Double? }
                    let meta: Meta?
                }
                let result: [Result]?
            }
            let chart: Chart?
        }
        guard let decoded = try? JSONDecoder().decode(ChartResponse.self, from: data),
              let price = decoded.chart?.result?.first?.meta?.regularMarketPrice,
              price > 0 else {
            return nil
        }
        return Int64((price * 100.0).rounded())
    }
}
