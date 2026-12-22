import XCTest
@testable import fintrack

final class FintrackCoreTests: XCTestCase {

    func testParseCentsAndDates() throws {
        XCTAssertEqual(try Importers.parseCents("$1,234.56"), 123_456)
        XCTAssertEqual(try Importers.parseCents("(12.00)"), -1_200)
        XCTAssertEqual(try Importers.parseCents("-3"), -300)
        XCTAssertEqual(try Importers.parseDate("03/15/2026"), "2026-03-15")
        XCTAssertEqual(try Importers.parseDate("2026-03-15T12:00:00Z"), "2026-03-15")
        // Two-digit years must land in this century, not year 26 AD
        let twoDigit = try Importers.parseDate("03/15/26")
        XCTAssertTrue(twoDigit.hasPrefix("20"), "expected 20xx, got \(twoDigit)")
        XCTAssertEqual(twoDigit, "2026-03-15")
    }

    func testChaseCSVImportAndDedupe() throws {
        let csv = """
        Transaction Date,Post Date,Description,Category,Type,Amount,Memo
        03/01/2026,03/02/2026,BLUE BOTTLE COFFEE #12,Food & Drink,Sale,-6.85,
        03/01/2026,03/02/2026,BLUE BOTTLE COFFEE #12,Food & Drink,Sale,-6.85,
        03/05/2026,03/06/2026,PAYMENT THANK YOU - WEB,,Payment,500.00,
        """
        let (fmt, rows) = try Importers.parseCSV(csv)
        XCTAssertEqual(fmt, "chase-credit")
        XCTAssertEqual(rows.count, 3)

        let db = try FintrackDatabase(path: ":memory:")
        let first = try db.importRows(rows, accountName: "chase-sapphire", kind: .credit, sourceFile: "chase.csv", format: fmt)
        XCTAssertEqual(first.added, 3)
        XCTAssertEqual(first.skipped, 0)

        // Re-importing the exact same file skips all 3 rows
        let second = try db.importRows(rows, accountName: "chase-sapphire", kind: .credit, sourceFile: "chase.csv", format: fmt)
        XCTAssertEqual(second.added, 0)
        XCTAssertEqual(second.skipped, 3)

        // fetchTransactions excludes Transfer rows (mirrors the analysis filters)
        let txs = try db.fetchTransactions()
        XCTAssertEqual(txs.count, 2)
        XCTAssertTrue(txs.allSatisfy { $0.category == "Coffee" })

        // The Transfer row is still in the ledger, just not in spending drill-downs
        let totalRows = try db.query("SELECT COUNT(*) FROM transactions") { stmt in
            FintrackDatabase.colInt64(stmt, 0) ?? 0
        }
        XCTAssertEqual(totalRows.first, 3)
        let transferRows = try db.query("SELECT COUNT(*) FROM transactions WHERE category = 'Transfer'") { stmt in
            FintrackDatabase.colInt64(stmt, 0) ?? 0
        }
        XCTAssertEqual(transferRows.first, 1)
    }

    func testOFXParser() throws {
        let ofx = """
        <OFX>
        <BANKTRANLIST>
        <STMTTRN>
        <DTPOSTED>20260310120000
        <TRNAMT>-42.50
        <FITID>FIT123
        <NAME>TRADER JOE'S
        </STMTTRN>
        </BANKTRANLIST>
        </OFX>
        """
        let rows = Importers.parseOFX(ofx)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].date, "2026-03-10")
        XCTAssertEqual(rows[0].amountCents, -4_250)
        XCTAssertEqual(rows[0].fitid, "FIT123")
    }

    func testTransferPairing() throws {
        let db = try FintrackDatabase(path: ":memory:")
        let outRows = [ParsedTx(date: "2026-03-10", amountCents: -75_000, description: "UNRECOGNIZED BANK DRAFT")]
        let inRows = [ParsedTx(date: "2026-03-12", amountCents: 75_000, description: "UNRECOGNIZED CARD CREDIT")]
        try db.importRows(outRows, accountName: "checking", kind: .checking, sourceFile: "c.csv", format: "generic")
        try db.importRows(inRows, accountName: "card", kind: .credit, sourceFile: "cc.csv", format: "generic")

        let paired = try db.query("SELECT category, category_source FROM transactions") { stmt in
            (FintrackDatabase.colString(stmt, 0), FintrackDatabase.colString(stmt, 1))
        }
        XCTAssertEqual(paired.count, 2)
        XCTAssertTrue(paired.allSatisfy { $0.0 == "Transfer" && $0.1 == "paired" })
    }

    func testPositionsCSVAndPortfolioDrift() throws {
        let csv = """
        Account Name,Symbol,Description,Quantity,Last Price,Current Value,Cost Basis Total
        Fidelity Taxable,SCHX,Schwab Large Cap,100,$25.00,$2500.00,$2000.00
        Fidelity Taxable,SCHE,Schwab Emerging,10,$30.00,$300.00,$280.00
        """
        let holdings = try Importers.parsePositionsCSV(csv)
        XCTAssertEqual(holdings.count, 2)
        XCTAssertEqual(holdings[0].gainLossCents, 50_000)

        let cfg = PortfolioConfig(targets: ["SCHX": 70, "SCHE": 30], rebalanceBandPP: 5.0)
        let summary = PortfolioEngine.analyze(holdings: holdings, config: cfg)
        XCTAssertEqual(summary.totalCents, 280_000)
        XCTAssertTrue(summary.outsideBand.contains("SCHE"))
    }

    func testDemoSeederAndAnalysis() throws {
        let db = try FintrackDatabase(path: ":memory:")
        try DemoSeeder.seed(db)

        let cashflow = try AnalysisEngine.monthlyCashflow(db)
        XCTAssertEqual(cashflow.count, 6)
        XCTAssertTrue(cashflow.allSatisfy { $0.incomeCents > 0 && $0.spendingCents > 0 })

        let recurring = try AnalysisEngine.recurringCharges(db)
        XCTAssertFalse(recurring.isEmpty)

        let holdings = try db.fetchHoldings()
        let portfolio = PortfolioEngine.analyze(holdings: holdings, config: DemoSeeder.demoPortfolioConfig)
        XCTAssertGreaterThan(portfolio.totalCents, 0)
        XCTAssertTrue(portfolio.outsideBand.contains("SCHE"))

        let nw = try AnalysisEngine.computeNetWorth(db, holdingsTotalCents: portfolio.totalCents)
        XCTAssertGreaterThan(nw.netWorthCents, 0)
        XCTAssertGreaterThan(nw.debtCents, 0)

        let steps = PortfolioEngine.buildNextSteps(
            portfolio: portfolio,
            netWorth: nw,
            cashflow: cashflow,
            config: DemoSeeder.demoPortfolioConfig,
            savedStatuses: [:]
        )
        XCTAssertFalse(steps.isEmpty)
    }

    // MARK: - SimpleFIN / SnapTrade decoding

    func testSimpleFINDecodesDecimalStrings() throws {
        let json = """
        {"errors": [], "accounts": [
            {"org": {"name": "Chase"}, "name": "Sapphire Preferred", "balance": "-123.45",
             "balance-date": 1792540800, "transactions": [
                 {"id": "t1", "posted": 1792454400, "amount": "-15.49", "description": "NETFLIX.COM"},
                 {"id": "t3", "posted": 1792454400, "amount": "300.00", "description": "Payment Thank You-Mobile"}]}
        ]}
        """
        let payload = try JSONDecoder().decode(SimpleFINClient.SFPayload.self, from: Data(json.utf8))
        let acct = try XCTUnwrap(payload.accounts?.first)
        XCTAssertEqual(acct.balance, -123.45)
        XCTAssertEqual(acct.balanceDate, 1792540800)
        XCTAssertEqual(acct.transactions?.count, 2)
        XCTAssertEqual(acct.transactions?.first?.amount, -15.49)
        XCTAssertEqual(acct.transactions?.last?.amount, 300.0)
    }

    func testSnapTradeSignatureIncludesNullContent() {
        // Same canonical form as the desktop client: content is null for bodyless requests.
        let sig = SnapTradeClient.sign(
            consumerKey: "k",
            path: "/api/v1/accounts",
            query: "clientId=c&timestamp=1",
            body: nil
        )
        XCTAssertEqual(sig, "uRsDW9yjAktr61tJlBKaNsGsmrbpgMLNoHNL7pEgnKI=")
    }

    func testSimpleFINGuessKindCoversCardAndBrokerNames() throws {
        let mkSF: (String, String) -> SimpleFINClient.SFAccount = { org, name in
            let json = """
            {"org": {"name": "\(org)"}, "name": "\(name)", "balance": "1.00", "transactions": []}
            """
            return try! JSONDecoder().decode(SimpleFINClient.SFAccount.self, from: Data(json.utf8))
        }
        XCTAssertEqual(SimpleFINClient.guessKind(mkSF("American Express", "Blue Cash Everyday")), .credit)
        XCTAssertEqual(SimpleFINClient.guessKind(mkSF("Charles Schwab", "Roth IRA")), .retirement)
        XCTAssertEqual(SimpleFINClient.guessKind(mkSF("Charles Schwab", "Brokerage")), .brokerage)
        XCTAssertEqual(SimpleFINClient.guessKind(mkSF("Bank of America", "Advantage Savings")), .savings)
        XCTAssertEqual(SimpleFINClient.guessKind(mkSF("Some Bank", "Everyday Checking")), .checking)
    }

    func testNetWorthMixesHoldingsAndBalanceOnlyInvestmentAccounts() throws {
        let db = try FintrackDatabase(path: ":memory:")
        // Investment account A has positions rows; investment account B only has a synced balance
        _ = try db.getOrCreateAccount(name: "ira-a", kind: .retirement)
        _ = try db.getOrCreateAccount(name: "ira-b", kind: .retirement)
        _ = try db.setBalance(accountName: "ira-a", amountDollars: 1000)
        _ = try db.setBalance(accountName: "ira-b", amountDollars: 2000)
        try db.replaceHoldings([Holding(account: "ira-a", symbol: "VTI", description: "", valueCents: 150_000, quantity: 5, priceCents: 30_000, costBasisCents: nil)], forAccount: "ira-a")

        let nw = try AnalysisEngine.computeNetWorth(db, holdingsTotalCents: 150_000)
        // ira-a is represented by its $1,500 of positions; ira-b counts at its $2,000 balance
        XCTAssertEqual(nw.investmentsCents, 150_000 + 200_000)
        XCTAssertEqual(nw.netWorthCents, 350_000)
    }

    func testSimpleFINAutoCreatesAndNeverMergesAccounts() throws {
        let mkSF: (String, String) -> SimpleFINClient.SFAccount = { org, name in
            let json = """
            {"org": {"name": "\(org)"}, "name": "\(name)", "balance": "1.00", "transactions": []}
            """
            return try! JSONDecoder().decode(SimpleFINClient.SFAccount.self, from: Data(json.utf8))
        }
        let chase1 = mkSF("Chase", "Sapphire Preferred")
        let chase2 = mkSF("Chase", "Freedom Unlimited")
        let local = Account(id: 1, name: "chase-sapphire-preferred", kind: .credit)
        // Both same-bank accounts fuzzily match the one local account...
        XCTAssertEqual(SimpleFINClient.matchAccount(sf: chase1, existing: [local])?.name, local.name)
        XCTAssertEqual(SimpleFINClient.matchAccount(sf: chase2, existing: [local])?.name, local.name)
        // ...but once it's claimed in this sync, the second must not match it (no merging)
        XCTAssertNil(SimpleFINClient.matchAccount(sf: chase2, existing: [local], excluding: [local.name]))
    }

    func testSnapTradeParsePositionsHandlesBareArrayAndLegacyShapes() throws {
        // Bare array + decimal strings + object currency with extra fields + legacy symbol.symbol shape
        let bareArrayJSON = """
        [
          {
            "units": "10.5",
            "price": "250.00",
            "average_purchase_price": "200.00",
            "currency": {"id": 1, "code": "USD", "name": null},
            "instrument": {"raw_symbol": "VTI", "description": "Vanguard Total Stock", "kind": "etf"}
          },
          {
            "units": 4,
            "price": 100.0,
            "symbol": {"symbol": {"symbol": "SWPPX", "description": "Schwab S&P 500"}}
          }
        ]
        """
        let fromArray = try SnapTradeClient.parsePositions(data: Data(bareArrayJSON.utf8), accountLabel: "Schwab Roth IRA")
        XCTAssertEqual(fromArray.count, 2)
        XCTAssertEqual(fromArray[0].symbol, "VTI")
        XCTAssertEqual(fromArray[0].valueCents, 262_500)
        XCTAssertEqual(fromArray[0].costBasisCents, 210_000)
        XCTAssertEqual(fromArray[1].symbol, "SWPPX")
        XCTAssertEqual(fromArray[1].valueCents, 40_000)

        // Wrapped {"results": [...]} shape
        let wrappedJSON = """
        {"results": [{"units": 2, "price": 50.5, "instrument": {"symbol": "SCHD", "kind": "etf"}}]}
        """
        let fromWrapped = try SnapTradeClient.parsePositions(data: Data(wrappedJSON.utf8), accountLabel: "Schwab Roth IRA")
        XCTAssertEqual(fromWrapped.count, 1)
        XCTAssertEqual(fromWrapped[0].symbol, "SCHD")
        XCTAssertEqual(fromWrapped[0].valueCents, 10_100)
    }
}

