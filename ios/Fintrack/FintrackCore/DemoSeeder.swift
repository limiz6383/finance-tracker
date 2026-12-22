import Foundation

public enum DemoSeeder {
    public static let demoNotes = """
    ## Life right now
    - Rent a one-bedroom alone; paid on the 1st, payday on the 1st and 15th.
    ## Goals
    - Trip with friends in March, about $3,000.
    - Build long-term index portfolio while keeping 6 months of cash runway.
    ## Rules I want to hold myself to
    - Wait 48 hours before any non-essential purchase over $200.
    - Keep at least 6 months of expenses in high-yield savings.
    ## Cards and points
    - Dining and travel on Chase Sapphire; groceries on Amex.
    """

    public static let demoPortfolioConfig = PortfolioConfig(
        targets: [
            "SCHX": 45,
            "SCHA": 25,
            "SCHF": 15,
            "SCHE": 15
        ],
        assetClasses: [
            "SCHX": "US Large Cap",
            "FXAIX": "US Large Cap",
            "SCHA": "US Small Cap",
            "SCHF": "International Developed",
            "SCHE": "Emerging Markets",
            "MSFT": "Individual Stock",
            "NVDA": "Individual Stock",
            "CASH": "Cash"
        ],
        rebalanceBandPP: 5.0,
        emergencyFundMonths: 6.0,
        singleStockMaxPct: 15.0,
        primaryGoal: "Build long-term index portfolio while keeping 6 months of cash runway",
        riskTolerance: .growth,
        horizonYears: 25,
        investShareOfSurplus: 0.6,
        longTermOnly: true,
        plannedExpenses: [
            PlannedExpense(title: "Trip with friends", targetDate: "2027-03", amountCents: 300_000)
        ],
        spendingRules: [
            "Wait 48 hours before any non-essential purchase over $200.",
            "Keep at least 6 months of expenses in high-yield savings."
        ]
    )

    public static func seed(_ db: FintrackDatabase) throws {
        try Categorizer.seedDefaultRules(db)

        // Generate 6 months of realistic synthetic transactions ending in the current month
        let cal = Calendar(identifier: .gregorian)
        let now = Date()
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.locale = Locale(identifier: "en_US_POSIX")

        let monthFmt = DateFormatter()
        monthFmt.dateFormat = "yyyy-MM"
        monthFmt.locale = Locale(identifier: "en_US_POSIX")

        var checkingRows: [ParsedTx] = []
        var sapphireRows: [ParsedTx] = []
        var amexRows: [ParsedTx] = []
        var savingsRows: [ParsedTx] = []

        for offset in stride(from: -5, through: 0, by: 1) {
            guard let monthDate = cal.date(byAdding: .month, value: offset, to: now) else { continue }
            let ym = monthFmt.string(from: monthDate)

            // Income (1st & 15th)
            checkingRows.append(ParsedTx(date: "\(ym)-01", amountCents: 345_000, description: "ACME CORP PAYROLL DIRECT DEP"))
            checkingRows.append(ParsedTx(date: "\(ym)-15", amountCents: 345_000, description: "ACME CORP PAYROLL DIRECT DEP"))

            // Rent & Utilities
            checkingRows.append(ParsedTx(date: "\(ym)-01", amountCents: -225_000, description: "PARKVIEW APTS RENT PAYMENT"))
            checkingRows.append(ParsedTx(date: "\(ym)-05", amountCents: -8_450, description: "PG&E ELECTRIC & GAS"))
            checkingRows.append(ParsedTx(date: "\(ym)-07", amountCents: -6_500, description: "XFINITY INTERNET"))
            checkingRows.append(ParsedTx(date: "\(ym)-10", amountCents: -5_500, description: "T-MOBILE WIRELESS"))

            // Card payment transfer (paired / rule-tagged as Transfer)
            checkingRows.append(ParsedTx(date: "\(ym)-20", amountCents: -115_000, description: "PAYMENT TO CHASE CARD ENDING 4242"))
            sapphireRows.append(ParsedTx(date: "\(ym)-20", amountCents: 115_000, description: "PAYMENT THANK YOU - WEB"))

            // Savings interest
            savingsRows.append(ParsedTx(date: "\(ym)-28", amountCents: 4_850, description: "INTEREST PAID HYSA"))

            // Subscriptions (recurring!)
            sapphireRows.append(ParsedTx(date: "\(ym)-03", amountCents: -1_599, description: "SPOTIFY USA"))
            sapphireRows.append(ParsedTx(date: "\(ym)-08", amountCents: -2_299, description: "NETFLIX.COM"))
            sapphireRows.append(ParsedTx(date: "\(ym)-12", amountCents: -2_000, description: "OPENAI *CHATGPT SUBSCR"))
            sapphireRows.append(ParsedTx(date: "\(ym)-14", amountCents: -18_500, description: "EQUINOX FITNESS CLUB"))

            // Dining, Coffee, Rideshare, Travel
            let diningSpike: Int64 = offset == 0 ? 18_000 : 0 // current month anomaly for Insights!
            sapphireRows.append(ParsedTx(date: "\(ym)-04", amountCents: -685, description: "BLUE BOTTLE COFFEE #12"))
            sapphireRows.append(ParsedTx(date: "\(ym)-09", amountCents: -1_640, description: "SWEETGREEN DOWNTOWN"))
            sapphireRows.append(ParsedTx(date: "\(ym)-11", amountCents: -(7_800 + diningSpike), description: "KAMA SUSHI RESTAURANT"))
            sapphireRows.append(ParsedTx(date: "\(ym)-16", amountCents: -2_450, description: "UBER *TRIP"))
            sapphireRows.append(ParsedTx(date: "\(ym)-18", amountCents: -4_280, description: "DOORDASH*THAI BASIL"))
            sapphireRows.append(ParsedTx(date: "\(ym)-21", amountCents: -640, description: "PHILZ COFFEE"))
            if offset == -2 {
                sapphireRows.append(ParsedTx(date: "\(ym)-19", amountCents: -42_000, description: "UNITED AIRLINES"))
            }

            // Groceries & Shopping on Amex
            amexRows.append(ParsedTx(date: "\(ym)-02", amountCents: -12_430, description: "TRADER JOE'S #104"))
            amexRows.append(ParsedTx(date: "\(ym)-13", amountCents: -14_820, description: "WHOLE FOODS MARKET"))
            amexRows.append(ParsedTx(date: "\(ym)-22", amountCents: -9_650, description: "TRADER JOE'S #104"))
            amexRows.append(ParsedTx(date: "\(ym)-17", amountCents: -6_490, description: "AMAZON.COM*M92K1"))
            if offset == 0 {
                // One uncategorized merchant so quick-triage is visible
                amexRows.append(ParsedTx(date: "\(ym)-19", amountCents: -8_500, description: "LOCAL CERAMICS STUDIO"))
            }
        }

        try db.importRows(checkingRows, accountName: "bofa-checking", kind: .checking, sourceFile: "demo-checking.csv", format: "bofa-checking")
        try db.importRows(sapphireRows, accountName: "chase-sapphire", kind: .credit, sourceFile: "demo-sapphire.csv", format: "chase-credit")
        try db.importRows(amexRows, accountName: "amex", kind: .credit, sourceFile: "demo-amex.csv", format: "amex")
        try db.importRows(savingsRows, accountName: "hysa-savings", kind: .savings, sourceFile: "demo-savings.ofx", format: "ofx")

        // Account balances
        try db.setBalance(accountName: "bofa-checking", amountDollars: 6_850.00)
        try db.setBalance(accountName: "hysa-savings", amountDollars: 24_500.00)
        try db.setBalance(accountName: "chase-sapphire", amountDollars: 1_150.64)
        try db.setBalance(accountName: "amex", amountDollars: 485.00)

        // Brokerage holdings (with SCHE underweight & NVDA down 25% for rich advisor signals)
        let holdings: [Holding] = [
            Holding(account: "Fidelity Taxable", symbol: "SCHX", description: "Schwab U.S. Large-Cap ETF",
                    valueCents: 2_450_000, quantity: 980, priceCents: 2_500, costBasisCents: 2_010_000),
            Holding(account: "Fidelity Taxable", symbol: "SCHA", description: "Schwab U.S. Small-Cap ETF",
                    valueCents: 1_050_000, quantity: 400, priceCents: 2_625, costBasisCents: 980_000),
            Holding(account: "Fidelity Taxable", symbol: "SCHF", description: "Schwab International Equity ETF",
                    valueCents: 720_000, quantity: 360, priceCents: 2_000, costBasisCents: 675_000),
            Holding(account: "Fidelity Taxable", symbol: "SCHE", description: "Schwab Emerging Markets ETF",
                    valueCents: 210_000, quantity: 70, priceCents: 3_000, costBasisCents: 205_000),
            Holding(account: "Fidelity Taxable", symbol: "MSFT", description: "Microsoft Corp",
                    valueCents: 840_000, quantity: 21, priceCents: 40_000, costBasisCents: 610_000),
            Holding(account: "Fidelity Taxable", symbol: "NVDA", description: "NVIDIA Corp",
                    valueCents: 450_000, quantity: 30, priceCents: 15_000, costBasisCents: 600_000),
            Holding(account: "Fidelity Roth IRA", symbol: "FXAIX", description: "Fidelity 500 Index Fund",
                    valueCents: 1_820_000, quantity: 91, priceCents: 20_000, costBasisCents: 1_450_000)
        ]
        try db.replaceHoldings(holdings)

        // Net worth history snapshots over the last 6 months
        let baseCash: Int64 = 2_480_000
        let baseInv: Int64 = 6_450_000
        let baseDebt: Int64 = 185_000
        for (idx, offset) in stride(from: -5, through: 0, by: 1).enumerated() {
            guard let snapDate = cal.date(byAdding: .month, value: offset, to: now) else { continue }
            let day = df.string(from: snapDate)
            let cash = baseCash + Int64(idx) * 130_000
            let inv = baseInv + Int64(idx) * 218_000
            let debt = max(Int64(120_000), baseDebt - Int64(idx) * 4_500)
            let summary = NetWorthSummary(
                cashCents: cash,
                investmentsCents: inv,
                debtCents: debt,
                netWorthCents: cash + inv - debt,
                investmentsSource: "positions",
                accounts: [AccountBalance(accountId: 1, account: "bofa-checking", kind: .checking, balanceCents: cash, asOf: day, counted: true)],
                missingBalances: []
            )
            try db.recordSnapshot(summary, date: day)
        }
    }
}
