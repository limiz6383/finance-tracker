import Foundation

public enum AccountKind: String, Codable, CaseIterable, Identifiable, Sendable {
    case checking
    case savings
    case credit
    case brokerage
    case retirement

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .checking: return "Checking"
        case .savings: return "Savings"
        case .credit: return "Credit Card"
        case .brokerage: return "Brokerage"
        case .retirement: return "Retirement"
        }
    }

    public var isInvestment: Bool {
        self == .brokerage || self == .retirement
    }
}

public struct Account: Identifiable, Hashable, Codable, Sendable {
    public let id: Int64
    public let name: String
    public let institution: String?
    public let kind: AccountKind
    public let currency: String

    public init(id: Int64, name: String, institution: String? = nil, kind: AccountKind, currency: String = "USD") {
        self.id = id
        self.name = name
        self.institution = institution
        self.kind = kind
        self.currency = currency
    }
}

public struct ParsedTx: Equatable, Sendable {
    public let date: String        // yyyy-mm-dd
    public let amountCents: Int64  // + in, - out
    public let description: String
    public let bankCategory: String?
    public let fitid: String?

    public init(date: String, amountCents: Int64, description: String, bankCategory: String? = nil, fitid: String? = nil) {
        self.date = date
        self.amountCents = amountCents
        self.description = description
        self.bankCategory = bankCategory
        self.fitid = fitid
    }
}

public struct Transaction: Identifiable, Hashable, Codable, Sendable {
    public let id: Int64
    public let accountId: Int64
    public let accountName: String
    public let accountKind: AccountKind
    public let date: String
    public let amountCents: Int64
    public let description: String
    public let merchant: String
    public let category: String?
    public let categorySource: String?
    public let bankCategory: String?

    public var displayCategory: String {
        category ?? "Uncategorized"
    }
}

public struct ImportResult: Equatable, Sendable {
    public let account: String
    public let format: String
    public let added: Int
    public let skipped: Int
}

public struct AccountBalance: Identifiable, Hashable, Codable, Sendable {
    public var id: String { account }
    public let accountId: Int64
    public let account: String
    public let kind: AccountKind
    public let balanceCents: Int64
    public let asOf: String
    public let counted: Bool
}

public struct NetWorthSummary: Equatable, Sendable {
    public let cashCents: Int64
    public let investmentsCents: Int64
    public let debtCents: Int64
    public let netWorthCents: Int64
    public let investmentsSource: String
    public let accounts: [AccountBalance]
    public let missingBalances: [String]
}

public struct NetWorthSnapshot: Identifiable, Hashable, Codable, Sendable {
    public var id: String { date }
    public let date: String
    public let cashCents: Int64
    public let investmentsCents: Int64
    public let debtCents: Int64
    public var netWorthCents: Int64 { cashCents + investmentsCents - debtCents }
}

public struct CashflowMonth: Identifiable, Hashable, Codable, Sendable {
    public var id: String { month }
    public let month: String        // yyyy-mm
    public let incomeCents: Int64
    public let spendingCents: Int64
    public var netCents: Int64 { incomeCents - spendingCents }
    public var savingsRate: Double? {
        incomeCents > 0 ? Double(incomeCents - spendingCents) / Double(incomeCents) : nil
    }
}

public struct CategorySpend: Identifiable, Hashable, Codable, Sendable {
    public var id: String { category }
    public let category: String
    public let cents: Int64
    public let share: Double
}

public struct MerchantSpend: Identifiable, Hashable, Codable, Sendable {
    public var id: String { merchant }
    public let merchant: String
    public let cents: Int64
    public let count: Int
    public let exampleDescription: String?
}

public struct CategoryAnomaly: Identifiable, Hashable, Sendable {
    public var id: String { category }
    public let category: String
    public let currentCents: Int64
    public let baselineCents: Int64
}

public struct RecurringCharge: Identifiable, Hashable, Codable, Sendable {
    public var id: String { merchant }
    public let merchant: String
    public let cadenceDays: Int
    public let typicalCents: Int64
    public let lastDate: String
    public let count: Int
    public let annualCents: Int64
}

public struct Insight: Identifiable, Hashable, Sendable {
    public enum Level: String, Sendable {
        case good, watch, note
    }
    public let id: String
    public let level: Level
    public let title: String
    public let detail: String

    public init(level: Level, title: String, detail: String) {
        self.id = "\(level.rawValue)|\(title)"
        self.level = level
        self.title = title
        self.detail = detail
    }
}

public struct Holding: Identifiable, Hashable, Codable, Sendable {
    public var id: String { "\(account)|\(symbol)" }
    public let account: String
    public let symbol: String
    public let description: String
    public let valueCents: Int64
    public let quantity: Double?
    public let priceCents: Int64?
    public let costBasisCents: Int64?

    public var gainLossCents: Int64? {
        guard let basis = costBasisCents else { return nil }
        return valueCents - basis
    }

    public var gainLossPct: Double? {
        guard let basis = costBasisCents, basis > 0 else { return nil }
        return Double(valueCents - basis) / Double(basis)
    }

    public var taxTreatment: String {
        let pattern = #"401|403|457|\bira\b|roth|hsa|retirement|pension|brokeragelink|tsp"#
        if account.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil {
            return "tax-advantaged"
        }
        return "taxable"
    }
}

public struct PortfolioConfig: Codable, Equatable, Sendable {
    public var targets: [String: Double]           // symbol -> target pct (0..100)
    public var assetClasses: [String: String]      // symbol -> asset class label
    public var rebalanceBandPP: Double             // percentage points, default 5.0
    public var emergencyFundMonths: Double         // default 6.0
    public var singleStockMaxPct: Double           // default 10.0

    public init(
        targets: [String: Double] = [:],
        assetClasses: [String: String] = [:],
        rebalanceBandPP: Double = 5.0,
        emergencyFundMonths: Double = 6.0,
        singleStockMaxPct: Double = 10.0
    ) {
        self.targets = targets
        self.assetClasses = assetClasses
        self.rebalanceBandPP = rebalanceBandPP
        self.emergencyFundMonths = emergencyFundMonths
        self.singleStockMaxPct = singleStockMaxPct
    }
}

public struct TargetDrift: Identifiable, Hashable, Sendable {
    public var id: String { symbol }
    public let symbol: String
    public let actualPct: Double
    public let targetPct: Double
    public let driftPP: Double
    public let rebalanceCents: Int64
    public let outsideBand: Bool
}

public struct PortfolioSummary: Equatable, Sendable {
    public let totalCents: Int64
    public let totalCostBasisCents: Int64
    public let holdings: [Holding]
    public let assetClassMix: [(name: String, cents: Int64, pct: Double)]
    public let targetDrift: [TargetDrift]
    public let outsideBand: [String]
    public let rebalanceBandPP: Double

    public static func == (lhs: PortfolioSummary, rhs: PortfolioSummary) -> Bool {
        lhs.totalCents == rhs.totalCents &&
        lhs.holdings == rhs.holdings &&
        lhs.targetDrift == rhs.targetDrift &&
        lhs.outsideBand == rhs.outsideBand
    }
}

public struct AdvisorSignal: Identifiable, Hashable, Sendable {
    public let id: String
    public let kind: String
    public let symbol: String?
    public let title: String
    public let detail: String
    public let severity: Insight.Level
}

public struct NextStep: Identifiable, Hashable, Codable, Sendable {
    public enum Status: String, Codable, Sendable {
        case open, done, dismissed
    }
    public let id: String
    public let priority: Int
    public let action: String      // rebalance, add, trim, watch, review
    public let symbol: String?
    public let title: String
    public let detail: String
    public let timing: String
    public let reasoning: [String]
    public let risks: [String]
    public var status: Status
}

public struct ChatMessage: Identifiable, Hashable, Codable, Sendable {
    public enum Role: String, Codable, Sendable {
        case user, assistant
    }
    public let id: UUID
    public let role: Role
    public let text: String
    public let timestamp: Date

    public init(id: UUID = UUID(), role: Role, text: String, timestamp: Date = Date()) {
        self.id = id
        self.role = role
        self.text = text
        self.timestamp = timestamp
    }
}

public enum MoneyFormatter {
    public static func format(_ cents: Int64, showSign: Bool = false) -> String {
        let negative = cents < 0
        let absDollars = Double(abs(cents)) / 100.0
        let nf = NumberFormatter()
        nf.numberStyle = .decimal
        nf.minimumFractionDigits = 2
        nf.maximumFractionDigits = 2
        let formatted = nf.string(from: NSNumber(value: absDollars)) ?? String(format: "%.2f", absDollars)
        if negative {
            return "-$\(formatted)"
        }
        return showSign && cents > 0 ? "+$\(formatted)" : "$\(formatted)"
    }

    public static func formatCompact(_ cents: Int64) -> String {
        let negative = cents < 0
        let absDollars = Double(abs(cents)) / 100.0
        let prefix = negative ? "-$" : "$"
        if absDollars >= 1_000_000 {
            return "\(prefix)\(String(format: "%.2fM", absDollars / 1_000_000))"
        }
        if absDollars >= 10_000 {
            return "\(prefix)\(String(format: "%.1fk", absDollars / 1_000))"
        }
        let nf = NumberFormatter()
        nf.numberStyle = .decimal
        nf.maximumFractionDigits = 0
        let s = nf.string(from: NSNumber(value: absDollars)) ?? String(format: "%.0f", absDollars)
        return "\(prefix)\(s)"
    }

    public static func formatMonth(_ yyyyMM: String) -> String {
        let parts = yyyyMM.split(separator: "-")
        guard parts.count == 2, let y = Int(parts[0]), let m = Int(parts[1]), (1...12).contains(m) else {
            return yyyyMM
        }
        let names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        return "\(names[m - 1]) \(y)"
    }
}
