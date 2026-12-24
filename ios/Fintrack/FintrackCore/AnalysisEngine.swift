import Foundation

public enum AnalysisEngine {
    public static let incomeCategories: Set<String> = [
        Categorizer.income, "Interest", "Tax refund", "Zelle received"
    ]

    private struct RawRow {
        let date: String
        let amountCents: Int64
        let merchant: String
        let description: String
        let category: String
        let kind: AccountKind
    }

    private static func fetchRows(_ db: FintrackDatabase, start: String? = nil, end: String? = nil) throws -> [RawRow] {
        var sql = """
            SELECT t.date, t.amount_cents, t.merchant, t.description,
                   COALESCE(t.category, 'Uncategorized') AS category, a.kind
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE COALESCE(t.category, '') != ?
              AND a.kind NOT IN ('brokerage', 'retirement')
        """
        var params: [Any?] = [Categorizer.transfer]
        if let start {
            sql += " AND t.date >= ?"
            params.append(start)
        }
        if let end {
            sql += " AND t.date < ?"
            params.append(end)
        }
        sql += " ORDER BY t.date"
        return try db.query(sql, params: params) { stmt in
            RawRow(
                date: FintrackDatabase.colString(stmt, 0) ?? "",
                amountCents: FintrackDatabase.colInt64(stmt, 1) ?? 0,
                merchant: FintrackDatabase.colString(stmt, 2) ?? "",
                description: FintrackDatabase.colString(stmt, 3) ?? "",
                category: FintrackDatabase.colString(stmt, 4) ?? "Uncategorized",
                kind: AccountKind(rawValue: FintrackDatabase.colString(stmt, 5) ?? "checking") ?? .checking
            )
        }
    }

    private static func isIncome(_ r: RawRow) -> Bool {
        r.amountCents > 0 && (
            incomeCategories.contains(r.category) ||
            (r.category == "Uncategorized" && r.kind != .credit)
        )
    }

    public static func shiftMonth(_ yyyyMM: String, delta: Int) -> String {
        let parts = yyyyMM.split(separator: "-")
        guard parts.count == 2, let y = Int(parts[0]), let m = Int(parts[1]) else { return yyyyMM }
        let idx = y * 12 + (m - 1) + delta
        let ny = idx >= 0 ? idx / 12 : (idx - 11) / 12
        let nm = ((idx % 12) + 12) % 12 + 1
        return String(format: "%04d-%02d", ny, nm)
    }

    public static func monthBounds(_ yyyyMM: String) -> (start: String, end: String) {
        ("\(yyyyMM)-01", "\(shiftMonth(yyyyMM, delta: 1))-01")
    }

    public static func monthsWithData(_ db: FintrackDatabase) throws -> [String] {
        try db.query("SELECT DISTINCT substr(date, 1, 7) AS m FROM transactions ORDER BY m") { stmt in
            FintrackDatabase.colString(stmt, 0) ?? ""
        }.filter { !$0.isEmpty }
    }

    public static func latestMonth(_ db: FintrackDatabase) throws -> String? {
        let rows = try db.query("SELECT MAX(date) FROM transactions") { stmt in
            FintrackDatabase.colString(stmt, 0)
        }
        guard let d = rows.first ?? nil, d.count >= 7 else { return nil }
        return String(d.prefix(7))
    }

    public static func monthlyCashflow(_ db: FintrackDatabase) throws -> [CashflowMonth] {
        var buckets: [String: (income: Int64, spending: Int64)] = [:]
        for r in try fetchRows(db) {
            let m = String(r.date.prefix(7))
            var cur = buckets[m] ?? (0, 0)
            if isIncome(r) {
                cur.income += r.amountCents
            } else {
                cur.spending += -r.amountCents
            }
            buckets[m] = cur
        }
        return buckets.keys.sorted().map { m in
            let v = buckets[m]!
            return CashflowMonth(month: m, incomeCents: v.income, spendingCents: v.spending)
        }
    }

    public static func spendingByCategory(_ db: FintrackDatabase, month: String) throws -> [CategorySpend] {
        let (start, end) = monthBounds(month)
        var totals: [String: Int64] = [:]
        for r in try fetchRows(db, start: start, end: end) {
            if !isIncome(r) {
                totals[r.category, default: 0] += -r.amountCents
            }
        }
        let positiveTotal = Double(max(totals.values.filter { $0 > 0 }.reduce(0, +), 1))
        return totals
            .filter { $0.value != 0 }
            .map { CategorySpend(category: $0.key, cents: $0.value, share: Double($0.value) / positiveTotal) }
            .sorted { $0.cents > $1.cents }
    }

    public static func topMerchants(_ db: FintrackDatabase, month: String? = nil, limit: Int = 10) throws -> [MerchantSpend] {
        let bounds = month.map(monthBounds)
        var totals: [String: (cents: Int64, count: Int, example: String)] = [:]
        for r in try fetchRows(db, start: bounds?.start, end: bounds?.end) where r.amountCents < 0 {
            var cur = totals[r.merchant] ?? (0, 0, r.description)
            cur.cents += -r.amountCents
            cur.count += 1
            totals[r.merchant] = cur
        }
        return totals
            .map { MerchantSpend(merchant: $0.key, cents: $0.value.cents, count: $0.value.count, exampleDescription: $0.value.example) }
            .sorted { $0.cents > $1.cents }
            .prefix(limit)
            .map { $0 }
    }

    public static func needsCategory(_ db: FintrackDatabase, limit: Int = 8) throws -> [MerchantSpend] {
        try db.query("""
            SELECT t.merchant, COUNT(*) AS n, SUM(t.amount_cents) AS total_cents, MIN(t.description) AS example
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE t.category IS NULL AND a.kind NOT IN ('brokerage', 'retirement')
            GROUP BY t.merchant
            ORDER BY ABS(SUM(t.amount_cents)) DESC
            LIMIT ?
        """, params: [limit]) { stmt in
            MerchantSpend(
                merchant: FintrackDatabase.colString(stmt, 0) ?? "",
                cents: abs(FintrackDatabase.colInt64(stmt, 2) ?? 0),
                count: Int(FintrackDatabase.colInt64(stmt, 1) ?? 0),
                exampleDescription: FintrackDatabase.colString(stmt, 3)
            )
        }
    }

    public static func categoryAnomalies(
        _ db: FintrackDatabase,
        month: String,
        factor: Double = 1.5,
        minCents: Int64 = 5_000
    ) throws -> [CategoryAnomaly] {
        let prior = [1, 2, 3].map { shiftMonth(month, delta: -$0) }
        var byMonth: [String: [String: Int64]] = [:]
        for m in prior + [month] {
            let list = try spendingByCategory(db, month: m)
            byMonth[m] = Dictionary(uniqueKeysWithValues: list.map { ($0.category, $0.cents) })
        }
        guard prior.contains(where: { !(byMonth[$0]?.isEmpty ?? true) }) else { return [] }

        var anomalies: [CategoryAnomaly] = []
        for (cat, cur) in byMonth[month] ?? [:] {
            let priorValues = prior.map { byMonth[$0]?[cat] ?? 0 }.sorted()
            let baseline = priorValues[priorValues.count / 2]
            if cur >= minCents && Double(cur) > factor * Double(baseline) {
                anomalies.append(CategoryAnomaly(category: cat, currentCents: cur, baselineCents: baseline))
            }
        }
        return anomalies.sorted { ($0.currentCents - $0.baselineCents) > ($1.currentCents - $1.baselineCents) }
    }

    public static func recurringCharges(_ db: FintrackDatabase, minOccurrences: Int = 3) throws -> [RecurringCharge] {
        var byMerchant: [String: [String: Int64]] = [:]
        for r in try fetchRows(db) where r.amountCents < 0 {
            byMerchant[r.merchant, default: [:]][r.date, default: 0] += -r.amountCents
        }
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.locale = Locale(identifier: "en_US_POSIX")
        df.timeZone = TimeZone(secondsFromGMT: 0)

        var out: [RecurringCharge] = []
        for (merchant, perDay) in byMerchant {
            let items = perDay.sorted { $0.key < $1.key }
            guard items.count >= minOccurrences else { continue }
            let dates = items.compactMap { df.date(from: $0.key) }
            guard dates.count == items.count else { continue }
            let gaps = zip(dates, dates.dropFirst()).map { Int($1.timeIntervalSince($0) / 86_400) }
            let sortedGaps = gaps.sorted()
            let cadence = Double(sortedGaps[sortedGaps.count / 2])
            let amounts = items.map(\.value)
            let sortedAmts = amounts.sorted()
            let typical = Double(sortedAmts[sortedAmts.count / 2])

            let gapOK = gaps.allSatisfy { abs(Double($0) - cadence) <= max(4.0, cadence * 0.2) }
            let amtOK = amounts.allSatisfy { abs(Double($0) - typical) <= max(100.0, typical * 0.15) }
            if gapOK && amtOK && cadence >= 6 && cadence <= 400 {
                let annual = Int64((typical * perYear(cadence)).rounded())
                out.append(RecurringCharge(
                    merchant: merchant,
                    cadenceDays: Int(cadence.rounded()),
                    typicalCents: Int64(typical.rounded()),
                    lastDate: items.last?.key ?? "",
                    count: items.count,
                    annualCents: annual
                ))
            }
        }
        return out.sorted { $0.annualCents > $1.annualCents }
    }

    private static func perYear(_ cadenceDays: Double) -> Double {
        for (lo, hi, n) in [(6.0, 8.0, 52.0), (13.0, 16.0, 26.0), (26.0, 35.0, 12.0), (85.0, 95.0, 4.0), (355.0, 375.0, 1.0)] {
            if cadenceDays >= lo && cadenceDays <= hi { return n }
        }
        return 365.0 / cadenceDays
    }

    // MARK: - Net Worth

    public static func computeNetWorth(_ db: FintrackDatabase, holdingsTotalCents: Int64) throws -> NetWorthSummary {
        var cash: Int64 = 0
        var debt: Int64 = 0
        var acctInvestments: Int64 = 0
        var lines: [AccountBalance] = []

        // Accounts with positions rows are represented by the holdings total; investment
        // accounts without any positions rows count at their synced balance, so a mix of
        // holdings-reporting and balance-only brokerages doesn't drop the latter.
        let accountsWithHoldings = Set(try db.query("SELECT DISTINCT account FROM holdings") { stmt in
            FintrackDatabase.colString(stmt, 0) ?? ""
        })

        for b in try db.latestBalances() {
            let counted: Bool
            if b.kind.isInvestment {
                counted = !accountsWithHoldings.contains(b.name)
                if counted { acctInvestments += b.balanceCents }
            } else if b.kind == .credit {
                if b.balanceCents < 0 {
                    debt += -b.balanceCents
                } else {
                    cash += b.balanceCents
                }
                counted = true
            } else {
                cash += b.balanceCents
                counted = true
            }
            lines.append(AccountBalance(
                accountId: b.accountId,
                account: b.name,
                kind: b.kind,
                balanceCents: b.balanceCents,
                asOf: b.date,
                counted: counted
            ))
        }

        let investments = holdingsTotalCents + acctInvestments
        let missing = try db.query("""
            SELECT name FROM accounts
            WHERE id NOT IN (SELECT account_id FROM balances)
              AND kind NOT IN ('brokerage', 'retirement')
            ORDER BY name
        """) { stmt in
            FintrackDatabase.colString(stmt, 0) ?? ""
        }

        return NetWorthSummary(
            cashCents: cash,
            investmentsCents: investments,
            debtCents: debt,
            netWorthCents: cash + investments - debt,
            investmentsSource: holdingsTotalCents != 0 ? "positions" : (acctInvestments != 0 ? "balances" : "none"),
            accounts: lines,
            missingBalances: missing
        )
    }

    // MARK: - Dashboard Insights

    public static func generateInsights(
        cashflow: [CashflowMonth],
        netWorth: NetWorthSummary,
        history: [NetWorthSnapshot],
        categories: [CategorySpend],
        anomalies: [CategoryAnomaly],
        recurring: [RecurringCharge],
        portfolio: PortfolioSummary,
        month: String?
    ) -> [Insight] {
        var out: [Insight] = []
        guard !cashflow.isEmpty else {
            out.append(Insight(
                level: .note,
                title: "Nothing imported yet",
                detail: "Import a bank CSV/OFX statement in Settings or switch on Demo Data to explore."
            ))
            return out
        }

        let latest = cashflow.last?.month
        let complete = cashflow.filter { $0.month != latest }
        let pool = complete.isEmpty ? cashflow : complete
        let recent = Array(pool.suffix(3))
        let inc = recent.reduce(Int64(0)) { $0 + $1.incomeCents }
        let sp = recent.reduce(Int64(0)) { $0 + $1.spendingCents }
        if inc > 0 {
            let rate = Double(inc - sp) / Double(inc)
            let level: Insight.Level = rate >= 0.2 ? .good : (rate < 0.05 ? .watch : .note)
            out.append(Insight(
                level: level,
                title: "Savings rate \(Int((rate * 100).rounded()))%",
                detail: "Over \(recent.count) month\(recent.count == 1 ? "" : "s") you kept \(MoneyFormatter.format(inc - sp)) of \(MoneyFormatter.format(inc)) income."
            ))
        }

        let recent6 = Array(pool.suffix(6))
        if !recent6.isEmpty {
            let avgSpend = Double(recent6.reduce(Int64(0)) { $0 + $1.spendingCents }) / Double(recent6.count)
            if avgSpend > 0 && netWorth.cashCents > 0 {
                let months = Double(netWorth.cashCents) / avgSpend
                out.append(Insight(
                    level: months >= 6 ? .good : .watch,
                    title: String(format: "Cash covers %.1f months of spending", months),
                    detail: "\(MoneyFormatter.format(netWorth.cashCents)) in cash against \(MoneyFormatter.format(Int64(avgSpend))) average monthly spending."
                ))
            }
        }

        for a in anomalies where a.category != "Uncategorized" {
            out.append(Insight(
                level: .watch,
                title: "\(a.category) is running high",
                detail: "\(MoneyFormatter.format(a.currentCents)) in \(MoneyFormatter.formatMonth(month ?? "")) vs usual \(MoneyFormatter.format(a.baselineCents))."
            ))
        }

        if !recurring.isEmpty {
            let annual = recurring.reduce(Int64(0)) { $0 + $1.annualCents }
            let biggest = recurring.prefix(3).map { "\($0.merchant.capitalized) (\(MoneyFormatter.format($0.typicalCents)))" }.joined(separator: ", ")
            out.append(Insight(
                level: .note,
                title: "\(recurring.count) recurring charges add up to \(MoneyFormatter.format(annual))/yr",
                detail: "Largest: \(biggest)."
            ))
        }

        let spent = categories.reduce(Int64(0)) { $0 + $1.cents }
        if let unc = categories.first(where: { $0.category == "Uncategorized" }), spent > 0, Double(unc.cents) / Double(spent) > 0.1 {
            let pct = Int((Double(unc.cents) / Double(spent) * 100).rounded())
            out.append(Insight(
                level: .watch,
                title: "\(pct)% of spending is uncategorized",
                detail: "Tap any uncategorized merchant in Spend to teach fintrack its category."
            ))
        }

        if !portfolio.outsideBand.isEmpty {
            let parts = portfolio.targetDrift
                .filter { portfolio.outsideBand.contains($0.symbol) }
                .map { String(format: "%@ is %.1f%% vs %.0f%% target", $0.symbol, $0.actualPct, $0.targetPct) }
                .joined(separator: "; ")
            out.append(Insight(
                level: .watch,
                title: "Portfolio outside rebalance band",
                detail: "\(parts) (band +/- \(Int(portfolio.rebalanceBandPP))pp)."
            ))
        }

        if history.count >= 2, let first = history.first, let last = history.last {
            let delta = last.netWorthCents - first.netWorthCents
            out.append(Insight(
                level: delta >= 0 ? .good : .watch,
                title: "Net worth \(delta >= 0 ? "up" : "down") \(MoneyFormatter.format(abs(delta)))",
                detail: "From \(MoneyFormatter.format(first.netWorthCents)) on \(first.date) to \(MoneyFormatter.format(last.netWorthCents))."
            ))
        }

        return out
    }
}
