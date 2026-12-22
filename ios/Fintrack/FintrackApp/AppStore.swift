import Foundation
import LocalAuthentication
import Observation
import SwiftUI

@Observable
@MainActor
public final class AppStore {
    public var useDemoData: Bool {
        didSet {
            UserDefaults.standard.set(useDemoData, forKey: "fintrack.useDemoData")
            loadDatabase()
        }
    }
    public var requireFaceID: Bool {
        didSet {
            UserDefaults.standard.set(requireFaceID, forKey: "fintrack.requireFaceID")
        }
    }
    public var isUnlocked: Bool = true

    // Dashboard state
    public var accounts: [Account] = []
    public var netWorth = NetWorthSummary(
        cashCents: 0, investmentsCents: 0, debtCents: 0, netWorthCents: 0,
        investmentsSource: "none", accounts: [], missingBalances: []
    )
    public var netWorthHistory: [NetWorthSnapshot] = []
    public var cashflow: [CashflowMonth] = []
    public var availableMonths: [String] = []
    public var selectedMonth: String = "" {
        didSet {
            if oldValue != selectedMonth {
                refreshMonthDetails()
            }
        }
    }
    public var categories: [CategorySpend] = []
    public var anomalies: [CategoryAnomaly] = []
    public var recurring: [RecurringCharge] = []
    public var uncategorizedMerchants: [MerchantSpend] = []
    public var insights: [Insight] = []

    // Portfolio & Advisor state
    public var portfolioConfig: PortfolioConfig = DemoSeeder.demoPortfolioConfig
    public var portfolio = PortfolioSummary(
        totalCents: 0, totalCostBasisCents: 0, holdings: [], assetClassMix: [],
        targetDrift: [], outsideBand: [], rebalanceBandPP: 5.0
    )
    public var signals: [AdvisorSignal] = []
    public var nextSteps: [NextStep] = []
    public var isRefreshingPrices: Bool = false

    // Notes & Chat
    public var userNotes: String = ""
    public var chatMessages: [ChatMessage] = []
    public var isSendingChat: Bool = false
    public var hasAPIKey: Bool = false

    // UI feedback
    public var statusBanner: String?
    public var errorMessage: String?

    private var db: FintrackDatabase?
    private var stepStatuses: [String: NextStep.Status] = [:]

    public init() {
        let savedDemo = UserDefaults.standard.object(forKey: "fintrack.useDemoData") as? Bool
        self.useDemoData = savedDemo ?? true
        self.requireFaceID = UserDefaults.standard.bool(forKey: "fintrack.requireFaceID")
        self.isUnlocked = !self.requireFaceID
        self.hasAPIKey = (KeychainHelper.loadAPIKey()?.isEmpty == false)
        loadStepStatuses()
        loadNotes()
        loadPortfolioConfig()
        loadDatabase()
    }

    // MARK: - Paths

    public var dataDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Fintrack", isDirectory: true)
        try? FileManager.default.createDirectory(at: base, withIntermediateDirectories: true)
        return base
    }

    public var activeDatabaseURL: URL {
        dataDirectory.appendingPathComponent(useDemoData ? "demo.db" : "finance.db")
    }

    private var notesURL: URL {
        dataDirectory.appendingPathComponent(useDemoData ? "demo-me.md" : "me.md")
    }

    private var portfolioConfigURL: URL {
        dataDirectory.appendingPathComponent(useDemoData ? "demo-portfolio.json" : "portfolio.json")
    }

    private var stepsURL: URL {
        dataDirectory.appendingPathComponent(useDemoData ? "demo-steps.json" : "steps.json")
    }

    // MARK: - Database lifecycle

    public func loadDatabase() {
        do {
            let dbURL = activeDatabaseURL
            let needsDemoSeed = useDemoData && !FileManager.default.fileExists(atPath: dbURL.path)
            let database = try FintrackDatabase(path: dbURL.path)
            try Categorizer.seedDefaultRules(database)
            self.db = database
            if needsDemoSeed {
                try DemoSeeder.seed(database)
                userNotes = DemoSeeder.demoNotes
                saveNotes(userNotes)
                portfolioConfig = DemoSeeder.demoPortfolioConfig
                savePortfolioConfig()
            } else {
                loadNotes()
                loadPortfolioConfig()
            }
            loadStepStatuses()
            refreshAll()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func resetDemoData() {
        guard useDemoData else { return }
        db = nil
        try? FileManager.default.removeItem(at: activeDatabaseURL)
        stepStatuses = [:]
        saveStepStatuses()
        loadDatabase()
        statusBanner = "Demo data reset."
    }

    public func refreshAll() {
        guard let db else { return }
        do {
            accounts = try db.listAccounts()
            cashflow = try AnalysisEngine.monthlyCashflow(db)
            availableMonths = try AnalysisEngine.monthsWithData(db).reversed()
            if selectedMonth.isEmpty || !availableMonths.contains(selectedMonth) {
                selectedMonth = availableMonths.first ?? ""
            }
            let holdings = try db.fetchHoldings()
            portfolio = PortfolioEngine.analyze(holdings: holdings, config: portfolioConfig)
            netWorth = try AnalysisEngine.computeNetWorth(db, holdingsTotalCents: portfolio.totalCents)
            netWorthHistory = try db.netWorthHistory()
            recurring = try AnalysisEngine.recurringCharges(db)
            uncategorizedMerchants = try AnalysisEngine.needsCategory(db)
            refreshMonthDetails()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func refreshMonthDetails() {
        guard let db else { return }
        do {
            if !selectedMonth.isEmpty {
                categories = try AnalysisEngine.spendingByCategory(db, month: selectedMonth)
                anomalies = try AnalysisEngine.categoryAnomalies(db, month: selectedMonth)
            } else {
                categories = []
                anomalies = []
            }
            insights = AnalysisEngine.generateInsights(
                cashflow: cashflow,
                netWorth: netWorth,
                history: netWorthHistory,
                categories: categories,
                anomalies: anomalies,
                recurring: recurring,
                portfolio: portfolio,
                month: selectedMonth.isEmpty ? nil : selectedMonth
            )
            signals = PortfolioEngine.computeSignals(
                portfolio: portfolio,
                netWorth: netWorth,
                cashflow: cashflow,
                config: portfolioConfig
            )
            nextSteps = PortfolioEngine.buildNextSteps(
                portfolio: portfolio,
                netWorth: netWorth,
                cashflow: cashflow,
                config: portfolioConfig,
                savedStatuses: stepStatuses
            )
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    // MARK: - Transactions & Categorization

    public func transactions(forCategory category: String) -> [Transaction] {
        guard let db else { return [] }
        return (try? db.fetchTransactions(
            month: selectedMonth.isEmpty ? nil : selectedMonth,
            category: category
        )) ?? []
    }

    public func recategorizeMerchant(_ merchant: String, to category: String) {
        guard let db else { return }
        do {
            _ = try Categorizer.rememberMerchant(db, merchant: merchant, category: category)
            refreshAll()
            statusBanner = "Set \(merchant.capitalized) to \(category)."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    // MARK: - Imports & Balances

    public func importStatement(url: URL, accountName: String, kind: AccountKind, invert: Bool = false) {
        guard let db else { return }
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        do {
            let text = try String(contentsOf: url, encoding: .utf8)
            let (fmt, rows) = try Importers.parseStatement(text: text, filename: url.lastPathComponent, invert: invert)
            let result = try db.importRows(
                rows,
                accountName: accountName.trimmingCharacters(in: .whitespacesAndNewlines),
                kind: kind,
                sourceFile: url.lastPathComponent,
                format: fmt
            )
            refreshAll()
            statusBanner = "Imported \(result.added) new transactions (\(result.skipped) duplicates skipped) into \(result.account)."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func importPositionsCSV(url: URL, defaultAccount: String = "Brokerage") {
        guard let db else { return }
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        do {
            let text = try String(contentsOf: url, encoding: .utf8)
            let holdings = try Importers.parsePositionsCSV(text, defaultAccountName: defaultAccount)
            guard !holdings.isEmpty else {
                errorMessage = "No holdings rows found in \(url.lastPathComponent)."
                return
            }
            try db.replaceHoldings(holdings)
            refreshAll()
            try db.recordSnapshot(netWorth)
            netWorthHistory = try db.netWorthHistory()
            statusBanner = "Imported \(holdings.count) positions."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func updateBalance(accountName: String, kind: AccountKind, amountDollars: Double) {
        guard let db else { return }
        do {
            _ = try db.getOrCreateAccount(name: accountName, kind: kind)
            _ = try db.setBalance(accountName: accountName, amountDollars: amountDollars)
            let freshNW = try AnalysisEngine.computeNetWorth(db, holdingsTotalCents: portfolio.totalCents)
            try db.recordSnapshot(freshNW)
            refreshAll()
            statusBanner = "Updated \(accountName) balance."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    // MARK: - Live Market Prices & Steps

    public func refreshPrices() async {
        guard let db, !portfolio.holdings.isEmpty else { return }
        isRefreshingPrices = true
        defer { isRefreshingPrices = false }
        let symbols = portfolio.holdings.map(\.symbol)
        let prices = await PortfolioEngine.fetchLatestPrices(symbols: symbols)
        guard !prices.isEmpty else {
            errorMessage = "Could not fetch live prices right now."
            return
        }
        do {
            try db.updateHoldingPrices(prices)
            refreshAll()
            try db.recordSnapshot(netWorth)
            netWorthHistory = try db.netWorthHistory()
            statusBanner = "Updated prices for \(prices.count) symbol\(prices.count == 1 ? "" : "s")."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func setStepStatus(_ stepId: String, status: NextStep.Status) {
        stepStatuses[stepId] = status
        saveStepStatuses()
        refreshMonthDetails()
    }

    // MARK: - Notes, Config, Keychain, Chat

    public func saveNotes(_ text: String) {
        userNotes = text
        try? text.write(to: notesURL, atomically: true, encoding: .utf8)
    }

    private func loadNotes() {
        if let text = try? String(contentsOf: notesURL, encoding: .utf8) {
            userNotes = text
        } else {
            userNotes = useDemoData ? DemoSeeder.demoNotes : ""
        }
    }

    private func savePortfolioConfig() {
        if let data = try? JSONEncoder().encode(portfolioConfig) {
            try? data.write(to: portfolioConfigURL)
        }
    }

    private func loadPortfolioConfig() {
        if let data = try? Data(contentsOf: portfolioConfigURL),
           let cfg = try? JSONDecoder().decode(PortfolioConfig.self, from: data) {
            portfolioConfig = cfg
        } else {
            portfolioConfig = useDemoData ? DemoSeeder.demoPortfolioConfig : PortfolioConfig()
        }
    }

    private func saveStepStatuses() {
        let raw = stepStatuses.mapValues(\.rawValue)
        if let data = try? JSONEncoder().encode(raw) {
            try? data.write(to: stepsURL)
        }
    }

    private func loadStepStatuses() {
        if let data = try? Data(contentsOf: stepsURL),
           let raw = try? JSONDecoder().decode([String: String].self, from: data) {
            stepStatuses = raw.compactMapValues { NextStep.Status(rawValue: $0) }
        } else {
            stepStatuses = [:]
        }
    }

    public func saveAPIKey(_ key: String) {
        _ = KeychainHelper.saveAPIKey(key)
        hasAPIKey = (KeychainHelper.loadAPIKey()?.isEmpty == false)
        statusBanner = hasAPIKey ? "Anthropic API key saved to Keychain." : "API key removed."
    }

    public func sendChat(_ text: String) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let userMsg = ChatMessage(role: .user, text: trimmed)
        let prior = chatMessages
        chatMessages.append(userMsg)
        isSendingChat = true
        defer { isSendingChat = false }

        do {
            let key = KeychainHelper.loadAPIKey() ?? ""
            let profile = AnthropicClient.buildProfile(
                netWorth: netWorth,
                cashflow: cashflow,
                categories: categories,
                recurring: recurring,
                portfolio: portfolio,
                notes: userNotes
            )
            let reply = try await AnthropicClient.ask(question: trimmed, history: prior, profile: profile, apiKey: key)
            chatMessages.append(ChatMessage(role: .assistant, text: reply))
        } catch {
            chatMessages.append(ChatMessage(role: .assistant, text: "Error: \(error.localizedDescription)"))
        }
    }

    // MARK: - Biometrics

    public func authenticate() async {
        let context = LAContext()
        var err: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else {
            isUnlocked = true
            return
        }
        do {
            let ok = try await context.evaluatePolicy(
                .deviceOwnerAuthentication,
                localizedReason: "Unlock fintrack to view your finances"
            )
            isUnlocked = ok
        } catch {
            isUnlocked = false
        }
    }
}
