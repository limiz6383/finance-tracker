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
    public var customCategories: [String] = []
    public var isAutoCategorizing: Bool = false

    /// Built-in categories plus user-created ones, for category pickers.
    public var pickerCategories: [String] {
        let base = Set(Categorizer.categories)
        return Categorizer.categories + customCategories.filter { !base.contains($0) }.sorted()
    }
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

    // Notes, Goals & Chat
    public var userNotes: String = ""
    public var hasCompletedGoalOnboarding: Bool = false
    public var dismissedCoachBanner: Bool = false
    public var chatMessages: [ChatMessage] = []
    public var isSendingChat: Bool = false
    public var hasAPIKey: Bool = false

    // UI feedback
    public var statusBanner: String?
    public var errorMessage: String?

    // Sync integration state
    public var simpleFINConnected: Bool = false
    public var snapTradeConnected: Bool = false
    public var isSyncing: Bool = false
    public var lastSimpleFINSyncDate: Date?
    public var lastSnapTradeSyncDate: Date?

    private var db: FintrackDatabase?
    private var stepStatuses: [String: NextStep.Status] = [:]

    private static let lastSimpleFINSyncKey = "fintrack.lastSimpleFINSync"
    private static let lastSnapTradeSyncKey = "fintrack.lastSnapTradeSync"

    public init() {
        let savedDemo = UserDefaults.standard.object(forKey: "fintrack.useDemoData") as? Bool
        self.useDemoData = savedDemo ?? true
        self.requireFaceID = UserDefaults.standard.bool(forKey: "fintrack.requireFaceID")
        self.isUnlocked = !self.requireFaceID
        self.hasAPIKey = (KeychainHelper.loadAPIKey()?.isEmpty == false)
        self.simpleFINConnected = SimpleFINClient.loadAccessURL() != nil
        self.snapTradeConnected = SnapTradeClient.loadCredentials()?.isValid == true
        self.lastSimpleFINSyncDate = UserDefaults.standard.object(forKey: Self.lastSimpleFINSyncKey) as? Date
        self.lastSnapTradeSyncDate = UserDefaults.standard.object(forKey: Self.lastSnapTradeSyncKey) as? Date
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

    private var onboardingDoneKey: String {
        useDemoData ? "fintrack.goalOnboardingDone.demo" : "fintrack.goalOnboardingDone.real"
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
            refreshOnboardingStatus()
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
            customCategories = (try? db.listCustomCategories()) ?? []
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

    /// Names with system meaning that can't work as user categories.
    private static let reservedCategoryNames: Set<String> = ["uncategorized", "zelle"]

    /// The canonical spelling of an existing category matching `name`, if any.
    private func existingCategory(matching name: String) -> String? {
        pickerCategories.first { $0.caseInsensitiveCompare(name) == .orderedSame }
    }

    public func addCategory(_ rawName: String) {
        let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, let db else { return }
        if Self.reservedCategoryNames.contains(name.lowercased()) {
            statusBanner = "\(name) is a built-in system category and can't be assigned directly."
            return
        }
        guard existingCategory(matching: name) == nil else {
            statusBanner = "\(name) already exists."
            return
        }
        do {
            try db.addCustomCategory(name)
            loadCustomCategories()
            statusBanner = "Added category \(name)."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    /// Create a category and immediately assign this merchant to it. If the name already
    /// exists under a different capitalization, assign to the existing spelling instead of
    /// creating a duplicate that splits spending totals.
    public func addCategory(_ rawName: String, assigning merchant: String) {
        let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        if let existing = existingCategory(matching: name) {
            recategorizeMerchant(merchant, to: existing)
            return
        }
        if Self.reservedCategoryNames.contains(name.lowercased()) {
            statusBanner = "\(name) is a built-in system category and can't be assigned directly."
            return
        }
        addCategory(name)
        recategorizeMerchant(merchant, to: name)
    }

    /// Send all uncategorized merchants to Claude in one batch and remember the results.
    public func autoCategorizeWithAI() {
        guard let db, !isAutoCategorizing else { return }
        let key = KeychainHelper.loadAPIKey() ?? ""
        guard !key.isEmpty else {
            errorMessage = "Add your Anthropic API key in Settings to auto-categorize with AI."
            return
        }
        let merchants = uncategorizedMerchants.map(\.merchant)
        guard !merchants.isEmpty else { return }
        isAutoCategorizing = true
        let cats = pickerCategories
        Task {
            defer { isAutoCategorizing = false }
            do {
                let mapping = try await AnthropicClient.categorizeMerchants(merchants, categories: cats, apiKey: key)
                var applied = 0
                for merchant in merchants {
                    guard let raw = mapping[merchant],
                          let cat = cats.first(where: { $0.caseInsensitiveCompare(raw) == .orderedSame }) else { continue }
                    // The user may have assigned this merchant manually while Claude was
                    // responding — their explicit choice wins over the stale batch.
                    let alreadyAssigned = ((try? db.query(
                        "SELECT 1 FROM merchant_categories WHERE merchant = ?",
                        params: [merchant]
                    ) { _ in true }) ?? []).isEmpty == false
                    if alreadyAssigned { continue }
                    _ = try? Categorizer.rememberMerchant(db, merchant: merchant, category: cat, source: "ai")
                    applied += 1
                }
                refreshAll()
                statusBanner = applied > 0
                    ? "AI categorized \(applied) of \(merchants.count) merchants."
                    : "AI couldn't match any merchants to your categories."
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    public func loadCustomCategories() {
        guard let db else { return }
        customCategories = (try? db.listCustomCategories()) ?? []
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
            // Replace per account only, so importing one broker's CSV doesn't wipe other accounts.
            let accountsInFile = Set(holdings.map(\.account))
            for account in accountsInFile {
                let rows = holdings.filter { $0.account == account }
                try db.replaceHoldings(rows, forAccount: account)
            }
            refreshAll()
            try db.recordSnapshot(netWorth)
            netWorthHistory = try db.netWorthHistory()
            statusBanner = "Imported \(holdings.count) positions across \(accountsInFile.count) account\(accountsInFile.count == 1 ? "" : "s")."
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func updateBalance(accountName: String, kind: AccountKind, amountDollars: Double) {
        guard let db else { return }
        do {
            _ = try db.getOrCreateAccount(name: accountName, kind: kind)
            // getOrCreateAccount keeps the stored kind for existing accounts, so apply
            // the user's correction before setBalance reads it for the credit sign rule.
            try db.run("UPDATE accounts SET kind = ? WHERE name = ?", params: [kind.rawValue, accountName])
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
        // The user may have switched data mode (demo/real) while prices were fetching,
        // which swaps self.db. Bail out instead of writing into the wrong ledger.
        guard let current = self.db, current === db else { return }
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

    public func updatePortfolioConfig(_ config: PortfolioConfig) {
        portfolioConfig = config
        savePortfolioConfig()
        refreshAll()
        statusBanner = "Goals & portfolio rules saved."
    }

    public func markGoalOnboardingComplete() {
        UserDefaults.standard.set(true, forKey: onboardingDoneKey)
        hasCompletedGoalOnboarding = true
    }

    private func refreshOnboardingStatus() {
        hasCompletedGoalOnboarding = UserDefaults.standard.bool(forKey: onboardingDoneKey)
    }

    /// Bumped whenever the coach saves a plan, so open forms know their stored data changed.
    public private(set) var planRevision: Int = 0

    private static let coachPlanMarker = "<!-- fintrack-coach-plan -->"

    public func applyCoachPlan(_ plan: CoachPlan) {
        portfolioConfig = plan.applying(to: portfolioConfig)
        savePortfolioConfig()
        let cleanedMarkdown = plan.meMarkdown.trimmingCharacters(in: .whitespacesAndNewlines)
        if !cleanedMarkdown.isEmpty {
            // Merge into existing notes instead of replacing them: the coach plan only knows
            // the conversation, while the notes may carry context the user wrote earlier.
            let section = "\(Self.coachPlanMarker)\n\n\(cleanedMarkdown)"
            let existing = userNotes.trimmingCharacters(in: .whitespacesAndNewlines)
            if existing.isEmpty {
                saveNotes(section)
            } else if let range = existing.range(of: Self.coachPlanMarker) {
                saveNotes(String(existing[existing.startIndex..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines) + "\n\n" + section)
            } else {
                saveNotes(existing + "\n\n" + section)
            }
        }
        markGoalOnboardingComplete()
        planRevision += 1
        refreshAll()
        statusBanner = "Financial plan & goals saved."
    }

    public func coachFinancialSnapshot() -> (summaryLine: String?, detailedSnapshot: String, hasData: Bool) {
        let hasData = !accounts.isEmpty || !cashflow.isEmpty || !portfolio.holdings.isEmpty
        guard hasData else {
            return (nil, "", false)
        }
        let summaryLine = "Net worth \(MoneyFormatter.format(netWorth.netWorthCents)), cash \(MoneyFormatter.format(netWorth.cashCents)), invested \(MoneyFormatter.format(netWorth.investmentsCents))"
        let detailed = AnthropicClient.buildProfile(
            netWorth: netWorth,
            cashflow: cashflow,
            categories: categories,
            recurring: recurring,
            portfolio: portfolio,
            config: portfolioConfig,
            notes: ""
        )
        return (summaryLine, detailed, true)
    }

    public func sendCoachTurn(messages: [ChatMessage], forceWrapUp: Bool) async throws -> CoachTurnResponse {
        let key = KeychainHelper.loadAPIKey() ?? ""
        let snap = coachFinancialSnapshot()
        let prompt = GoalCoachEngine.systemPrompt(
            financialSnapshot: snap.detailedSnapshot,
            existingNotes: userNotes,
            existingConfig: portfolioConfig,
            readyToWrapUp: forceWrapUp
        )
        let raw = try await AnthropicClient.coachTurn(messages: messages, systemPrompt: prompt, apiKey: key)
        return GoalCoachEngine.parseAIResponse(raw)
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
                config: portfolioConfig,
                notes: userNotes
            )
            let reply = try await AnthropicClient.ask(question: trimmed, history: prior, profile: profile, apiKey: key)
            chatMessages.append(ChatMessage(role: .assistant, text: reply))
        } catch {
            chatMessages.append(ChatMessage(role: .assistant, text: "Error: \(error.localizedDescription)"))
        }
    }

    // MARK: - SimpleFIN Integration

    public func connectSimpleFIN(setupToken: String) async {
        do {
            let accessURL = try await SimpleFINClient.claim(setupToken: setupToken)
            simpleFINConnected = true
            statusBanner = "SimpleFIN connected. Syncing now..."
            await syncSimpleFIN(accessURL: accessURL)
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func syncSimpleFIN(accessURL: String? = nil) async {
        guard let db else { return }
        guard let url = accessURL ?? SimpleFINClient.loadAccessURL() else {
            errorMessage = SimpleFINError.missingAccessURL.localizedDescription
            return
        }
        isSyncing = true
        defer { isSyncing = false }
        do {
            let summary = try await SimpleFINClient.sync(db: db, accessURL: url, days: 30)
            lastSimpleFINSyncDate = Date()
            UserDefaults.standard.set(lastSimpleFINSyncDate, forKey: Self.lastSimpleFINSyncKey)
            refreshAll()
            let note: String
            if summary.totalAdded > 0 {
                note = "SimpleFIN sync: \(summary.totalAdded) new transactions."
            } else {
                note = "SimpleFIN sync: no new transactions."
            }
            statusBanner = note
            // The user may have switched data modes mid-sync — don't write this ledger's
            // snapshot into a database that now belongs to the other mode.
            if let current = self.db, current === db {
                try? db.recordSnapshot(netWorth)
                netWorthHistory = (try? db.netWorthHistory()) ?? netWorthHistory
            }
        } catch {
            errorMessage = "SimpleFIN sync failed: \(error.localizedDescription)"
        }
    }

    public func disconnectSimpleFIN() {
        SimpleFINClient.deleteAccessURL()
        simpleFINConnected = false
        statusBanner = "SimpleFIN disconnected."
    }

    // MARK: - SnapTrade Integration

    public func connectSnapTrade(clientId: String, consumerKey: String) async {
        let creds = SnapTradeClient.Credentials(
            clientId: clientId.trimmingCharacters(in: .whitespacesAndNewlines),
            consumerKey: consumerKey.trimmingCharacters(in: .whitespacesAndNewlines),
            userId: nil,
            userSecret: nil
        )
        guard creds.isValid else {
            errorMessage = "Enter both the client ID and consumer key."
            return
        }
        do {
            try await SnapTradeClient.validateAndSave(creds: creds)
            snapTradeConnected = true
            statusBanner = "SnapTrade connected. Syncing holdings..."
            await syncSnapTrade()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func syncSnapTrade() async {
        guard let db else { return }
        guard let creds = SnapTradeClient.loadCredentials() else {
            errorMessage = SnapTradeError.notConfigured.localizedDescription
            return
        }
        isSyncing = true
        defer { isSyncing = false }
        do {
            let results = try await SnapTradeClient.sync(db: db, creds: creds)
            lastSnapTradeSyncDate = Date()
            UserDefaults.standard.set(lastSnapTradeSyncDate, forKey: Self.lastSnapTradeSyncKey)
            refreshAll()
            let total = results.reduce(0) { $0 + $1.count }
            statusBanner = "SnapTrade sync: \(total) holdings across \(results.count) account\(results.count == 1 ? "" : "s")."
            if let current = self.db, current === db {
                try? db.recordSnapshot(netWorth)
                netWorthHistory = (try? db.netWorthHistory()) ?? netWorthHistory
            }
        } catch {
            errorMessage = "SnapTrade sync failed: \(error.localizedDescription)"
        }
    }

    public func disconnectSnapTrade() {
        SnapTradeClient.deleteCredentials()
        snapTradeConnected = false
        statusBanner = "SnapTrade disconnected."
    }

    // MARK: - Daily Auto-Refresh

    /// Checks whether a daily refresh is needed (24+ hours since last sync) and runs it.
    /// Call when the app becomes active or reaches foreground.
    public func performDailyRefreshIfNeeded() {
        guard !useDemoData else { return } // don't auto-refresh demo data
        guard simpleFINConnected || snapTradeConnected else { return }

        let now = Date()
        let dayAgo = now.addingTimeInterval(-86400)

        let needsSimpleFIN = simpleFINConnected && (lastSimpleFINSyncDate == nil || lastSimpleFINSyncDate! < dayAgo)
        let needsSnapTrade = snapTradeConnected && (lastSnapTradeSyncDate == nil || lastSnapTradeSyncDate! < dayAgo)

        guard needsSimpleFIN || needsSnapTrade else { return }

        Task {
            if needsSimpleFIN {
                await syncSimpleFIN()
            }
            if needsSnapTrade {
                await syncSnapTrade()
            }
        }
    }

    // MARK: - Biometrics

    public var deviceAuthUnavailable: Bool = false

    public func authenticate() async {
        let context = LAContext()
        var err: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else {
            // Fail closed: no device passcode means the lock cannot be verified.
            // The user can set a passcode in iOS Settings, or disable the app lock after wiping app data.
            deviceAuthUnavailable = true
            isUnlocked = false
            return
        }
        deviceAuthUnavailable = false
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

    /// Re-locks the app when it leaves the foreground, so reopening requires authentication again.
    public func relockForBackground() {
        guard requireFaceID else { return }
        isUnlocked = false
    }
}
