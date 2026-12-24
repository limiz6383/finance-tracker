import Foundation

public struct CompiledRule {
    public let regex: NSRegularExpression
    public let category: String
}

public struct LoadedRules {
    public let rules: [CompiledRule]
    public let memory: [String: String]
}

public enum Categorizer {
    public static let transfer = "Transfer"
    public static let income = "Income"

    public static let categories: [String] = [
        "Groceries", "Dining", "Night out", "Coffee", "Food delivery", "Rent", "Utilities", "Phone", "Insurance", "Transit",
        "Rideshare", "Gas", "Auto", "Travel", "Subscriptions", "Entertainment", "Shopping", "Home", "Personal",
        "Health", "Fitness", "Pets", "Education", "Gifts", "Services", "Fees", "Cash", "Zelle sent", "Zelle received",
        "Transfer", "Income", "Interest", "Tax refund"
    ]

    /// Built-in categories plus any the user created in the UI.
    public static func allCategories(db: FintrackDatabase) -> [String] {
        let custom = (try? db.listCustomCategories()) ?? []
        let base = Set(categories)
        return categories + custom.filter { !base.contains($0) }.sorted()
    }

    public static let defaultRules: [(pattern: String, category: String, priority: Int)] = [
        // Transfers
        ("PAYMENT THANK YOU", transfer, 10),
        ("PAYMENT - THANK YOU", transfer, 10),
        ("ACH PMT", transfer, 10),
        ("BALANCE TRANSFER", transfer, 10),
        ("VENMO", transfer, 15),
        ("AUTOPAY", transfer, 10),
        ("AUTOMATIC PAYMENT", transfer, 10),
        ("ONLINE TRANSFER", transfer, 10),
        ("CREDIT CARD PAYMENT", transfer, 10),
        ("CARD PAYMENT", transfer, 10),
        ("PAYMENT TO CHASE CARD", transfer, 10),
        ("ONLINE PAYMENT", transfer, 12),
        ("EPAY", transfer, 20),
        ("SCHWAB", transfer, 30),
        ("FIDELITY", transfer, 30),
        ("VANGUARD", transfer, 30),
        ("ROBINHOOD", transfer, 30),
        ("ZELLE", "Zelle", 45),
        // Income
        ("PAYROLL", income, 10),
        ("DIRECT DEP", income, 10),
        ("SALARY", income, 10),
        ("GUSTO", income, 20),
        ("INTEREST PAID", "Interest", 10),
        ("INTEREST PAYMENT", "Interest", 10),
        ("INTEREST EARNED", "Interest", 10),
        ("DIVIDEND", "Interest", 20),
        ("IRS TREAS", "Tax refund", 10),
        ("TAX REFUND", "Tax refund", 10),
        // Housing & Bills
        ("RENT", "Rent", 60),
        ("MORTGAGE", "Rent", 55),
        ("PG&E", "Utilities", 50),
        ("COMCAST", "Utilities", 50),
        ("XFINITY", "Utilities", 50),
        ("CON EDISON", "Utilities", 50),
        ("SPECTRUM", "Utilities", 50),
        ("VERIZON", "Phone", 50),
        ("T-MOBILE", "Phone", 50),
        ("AT&T", "Phone", 50),
        ("GEICO", "Insurance", 50),
        ("LEMONADE", "Insurance", 50),
        // Food
        ("DOORDASH", "Food delivery", 50),
        ("UBER EATS", "Food delivery", 40),
        ("GRUBHUB", "Food delivery", 50),
        ("WHOLE FOODS", "Groceries", 50),
        ("WHOLEFDS", "Groceries", 50),
        ("TRADER JOE", "Groceries", 50),
        ("SAFEWAY", "Groceries", 50),
        ("COSTCO", "Groceries", 60),
        ("INSTACART", "Groceries", 50),
        ("SPROUTS", "Groceries", 50),
        ("H MART", "Groceries", 50),
        ("STARBUCKS", "Coffee", 50),
        ("BLUE BOTTLE", "Coffee", 50),
        ("PHILZ", "Coffee", 50),
        ("PEET", "Coffee", 50),
        ("DUNKIN", "Coffee", 50),
        ("COFFEE", "Coffee", 85),
        ("CAFE", "Coffee", 90),
        ("CHIPOTLE", "Dining", 50),
        ("SWEETGREEN", "Dining", 50),
        ("SHAKE SHACK", "Dining", 50),
        ("SUSHI", "Dining", 90),
        ("RAMEN", "Dining", 90),
        ("PIZZA", "Dining", 90),
        ("RESTAURANT", "Dining", 90),
        ("COCKTAIL", "Night out", 85),
        ("BREWERY", "Night out", 85),
        // Transport & Travel
        ("UBER", "Rideshare", 60),
        ("LYFT", "Rideshare", 50),
        ("CLIPPER", "Transit", 50),
        ("BART", "Transit", 50),
        ("MTA", "Transit", 60),
        ("SHELL OIL", "Gas", 50),
        ("CHEVRON", "Gas", 50),
        ("COSTCO GAS", "Gas", 40),
        ("UNITED AIRLINES", "Travel", 50),
        ("DELTA AIR", "Travel", 50),
        ("ALASKA AIR", "Travel", 50),
        ("AIRBNB", "Travel", 50),
        ("MARRIOTT", "Travel", 50),
        ("HILTON", "Travel", 50),
        // Subscriptions & Shopping
        ("NETFLIX", "Subscriptions", 50),
        ("SPOTIFY", "Subscriptions", 50),
        ("APPLE.COM/BILL", "Subscriptions", 40),
        ("YOUTUBE PREMIUM", "Subscriptions", 50),
        ("OPENAI", "Subscriptions", 50),
        ("ANTHROPIC", "Subscriptions", 50),
        ("AMAZON", "Shopping", 70),
        ("AMZN", "Shopping", 70),
        ("TARGET", "Shopping", 70),
        // Health & Fitness
        ("CVS", "Health", 60),
        ("WALGREENS", "Health", 60),
        ("EQUINOX", "Fitness", 50),
        ("CLASS PASS", "Fitness", 50),
        ("CLASSPASS", "Fitness", 50),
        ("GYM", "Fitness", 85)
    ]

    private static let bankCategoryMap: [String: String] = [
        "food & drink": "Dining",
        "restaurants": "Dining",
        "groceries": "Groceries",
        "supermarkets": "Groceries",
        "travel": "Travel",
        "shopping": "Shopping",
        "merchandise": "Shopping",
        "gas": "Gas",
        "bills & utilities": "Utilities",
        "health & wellness": "Health",
        "entertainment": "Entertainment",
        "personal": "Personal",
        "home": "Home",
        "automotive": "Auto",
        "fees & adjustments": "Fees"
    ]

    private static let directional: [String: (inCat: String, outCat: String)] = [
        "Zelle": ("Zelle received", "Zelle sent")
    ]

    public static func seedDefaultRules(_ db: FintrackDatabase) throws {
        for (pattern, category, priority) in defaultRules {
            try db.run(
                "INSERT OR IGNORE INTO category_rules(pattern, category, priority) VALUES (?, ?, ?)",
                params: [pattern, category, priority]
            )
        }
    }

    public static func loadRules(_ db: FintrackDatabase) throws -> LoadedRules {
        let ruleRows = try db.query(
            "SELECT pattern, category FROM category_rules ORDER BY priority, length(pattern) DESC"
        ) { stmt in
            (FintrackDatabase.colString(stmt, 0) ?? "", FintrackDatabase.colString(stmt, 1) ?? "")
        }
        var compiled: [CompiledRule] = []
        for (pattern, cat) in ruleRows {
            let escaped = NSRegularExpression.escapedPattern(for: pattern.uppercased())
            let expr = "(?<![A-Z0-9])\(escaped)(?![A-Z0-9])"
            if let rx = try? NSRegularExpression(pattern: expr, options: []) {
                compiled.append(CompiledRule(regex: rx, category: cat))
            }
        }
        let memRows = try db.query("SELECT merchant, category FROM merchant_categories") { stmt in
            (FintrackDatabase.colString(stmt, 0) ?? "", FintrackDatabase.colString(stmt, 1) ?? "")
        }
        var memory: [String: String] = [:]
        for (m, c) in memRows { memory[m] = c }
        return LoadedRules(rules: compiled, memory: memory)
    }

    public static func normalizeMerchant(_ description: String) -> String {
        let upper = description.uppercased()
        // Strip common POS prefixes and store numbers
        var cleaned = upper.replacingOccurrences(
            of: #"^(SQ \*|TST\*|SP \*|PAYPAL \*|POS DEBIT |DEBIT CARD PURCHASE |ACH DEBIT |CHECKCARD \d+ )"#,
            with: " ",
            options: .regularExpression
        )
        cleaned = cleaned.replacingOccurrences(of: #"#\d+"#, with: " ", options: .regularExpression)
        cleaned = cleaned.replacingOccurrences(of: #"[^A-Z0-9&'. ]"#, with: " ", options: .regularExpression)
        let words = cleaned.split(whereSeparator: { $0.isWhitespace }).map(String.init)
        if words.isEmpty {
            return String(upper.prefix(40))
        }
        return words.prefix(4).joined(separator: " ")
    }

    public static func categorize(
        description: String,
        bankCategory: String?,
        rules: LoadedRules,
        amountCents: Int64? = nil
    ) -> (category: String?, source: String?) {
        let merchant = normalizeMerchant(description)
        var result: (String?, String?) = (nil, nil)

        if let remembered = rules.memory[merchant] {
            result = (remembered, "memory")
        } else {
            let upper = description.uppercased()
            let nsUpper = upper as NSString
            let range = NSRange(location: 0, length: nsUpper.length)
            for rule in rules.rules {
                if rule.regex.firstMatch(in: upper, range: range) != nil {
                    result = (rule.category, "rule")
                    break
                }
            }
            if result.0 == nil, let bc = bankCategory {
                let key = bc.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                let candidates = [key, key.components(separatedBy: "-").last ?? key, key.components(separatedBy: "-").first ?? key]
                for c in candidates {
                    if let mapped = bankCategoryMap[c.trimmingCharacters(in: .whitespaces)] {
                        result = (mapped, "bank")
                        break
                    }
                }
            }
        }

        if let cat = result.0, let dir = directional[cat], let cents = amountCents, cents != 0 {
            return (cents > 0 ? dir.inCat : dir.outCat, result.1)
        }
        return result
    }

    @discardableResult
    public static func recategorize(_ db: FintrackDatabase, includeManual: Bool = false) throws -> Int {
        let rules = try loadRules(db)
        let whereClause = includeManual ? "" : "WHERE category_source IS NULL OR category_source != 'manual'"
        let rows = try db.query(
            "SELECT id, description, bank_category, category, amount_cents, merchant FROM transactions \(whereClause)"
        ) { stmt in
            (
                FintrackDatabase.colInt64(stmt, 0) ?? 0,
                FintrackDatabase.colString(stmt, 1) ?? "",
                FintrackDatabase.colString(stmt, 2),
                FintrackDatabase.colString(stmt, 3),
                FintrackDatabase.colInt64(stmt, 4) ?? 0,
                FintrackDatabase.colString(stmt, 5) ?? ""
            )
        }
        var changed = 0
        for (id, desc, bankCat, existingCat, cents, existingMerchant) in rows {
            let merchant = normalizeMerchant(desc)
            if merchant != existingMerchant {
                try db.run("UPDATE transactions SET merchant = ? WHERE id = ?", params: [merchant, id])
            }
            let (cat, src) = categorize(description: desc, bankCategory: bankCat, rules: rules, amountCents: cents)
            if cat != existingCat {
                try db.run("UPDATE transactions SET category = ?, category_source = ? WHERE id = ?", params: [cat, src, id])
                changed += 1
            }
        }
        return changed + (try linkTransfers(db))
    }

    @discardableResult
    public static func rememberMerchant(_ db: FintrackDatabase, merchant: String, category: String, source: String = "manual") throws -> Int {
        try db.run(
            "INSERT OR REPLACE INTO merchant_categories(merchant, category, source) VALUES (?, ?, ?)",
            params: [merchant, category, source]
        )
        return try recategorize(db)
    }

    /// Pairs uncategorized outflows from checking/savings with equal inflows on credit/checking/savings within `days`.
    @discardableResult
    public static func linkTransfers(_ db: FintrackDatabase, days: Int = 7) throws -> Int {
        struct TxStub { let id: Int64; let accountId: Int64; let date: String; let amountCents: Int64 }
        let outs = try db.query("""
            SELECT t.id, t.account_id, t.date, t.amount_cents
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE t.category IS NULL AND t.amount_cents < 0 AND a.kind IN ('checking', 'savings')
            ORDER BY t.date, t.id
        """) { stmt in
            TxStub(
                id: FintrackDatabase.colInt64(stmt, 0) ?? 0,
                accountId: FintrackDatabase.colInt64(stmt, 1) ?? 0,
                date: FintrackDatabase.colString(stmt, 2) ?? "",
                amountCents: FintrackDatabase.colInt64(stmt, 3) ?? 0
            )
        }
        var ins = try db.query("""
            SELECT t.id, t.account_id, t.date, t.amount_cents
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE t.category IS NULL AND t.amount_cents > 0 AND a.kind IN ('credit', 'checking', 'savings')
            ORDER BY t.date, t.id
        """) { stmt in
            TxStub(
                id: FintrackDatabase.colInt64(stmt, 0) ?? 0,
                accountId: FintrackDatabase.colInt64(stmt, 1) ?? 0,
                date: FintrackDatabase.colString(stmt, 2) ?? "",
                amountCents: FintrackDatabase.colInt64(stmt, 3) ?? 0
            )
        }

        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.locale = Locale(identifier: "en_US_POSIX")
        df.timeZone = TimeZone(secondsFromGMT: 0)

        func dayNumber(_ iso: String) -> Int? {
            guard let d = df.date(from: iso) else { return nil }
            return Int(d.timeIntervalSince1970 / 86_400)
        }

        var linked = 0
        for out in outs {
            guard let outDay = dayNumber(out.date) else { continue }
            var bestIdx: Int?
            var bestGap = Int.max
            for (idx, cand) in ins.enumerated() {
                if cand.amountCents != -out.amountCents || cand.accountId == out.accountId { continue }
                guard let inDay = dayNumber(cand.date) else { continue }
                let gap = abs(inDay - outDay)
                if gap <= days && gap < bestGap {
                    bestGap = gap
                    bestIdx = idx
                }
            }
            if let idx = bestIdx {
                let match = ins.remove(at: idx)
                try db.run("UPDATE transactions SET category = ?, category_source = 'paired' WHERE id = ?", params: [transfer, out.id])
                try db.run("UPDATE transactions SET category = ?, category_source = 'paired' WHERE id = ?", params: [transfer, match.id])
                linked += 2
            }
        }
        return linked
    }
}
