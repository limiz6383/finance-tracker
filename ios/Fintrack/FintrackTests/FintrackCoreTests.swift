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
}
