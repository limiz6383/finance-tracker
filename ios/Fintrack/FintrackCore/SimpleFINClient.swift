import Foundation
import Security

public enum SimpleFINError: Error, LocalizedError {
    case invalidToken
    case networkError(String)
    case missingAccessURL

    public var errorDescription: String? {
        switch self {
        case .invalidToken:
            return "That doesn't look like a valid SimpleFIN setup token. Copy the whole setup token from SimpleFIN Bridge."
        case .networkError(let msg):
            return msg
        case .missingAccessURL:
            return "SimpleFIN isn't connected yet. Paste your setup token in Settings to link it."
        }
    }
}

public enum SimpleFINClient {
    private static let userAgent = "fintrack-ios/1.0"

    private static let keychainService = "com.limiz6383.fintrack.simplefin"
    private static let keychainAccount = "access_url"

    // MARK: - Keychain credential storage

    public static func saveAccessURL(_ url: String) {
        deleteAccessURL()
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
            kSecValueData as String: Data(url.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        ]
        SecItemAdd(query as CFDictionary, nil)
    }

    public static func loadAccessURL() -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    public static func deleteAccessURL() {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount
        ]
        SecItemDelete(query as CFDictionary)
    }

    // MARK: - Claim a one-time setup token

    public static func claim(setupToken: String) async throws -> String {
        let trimmed = setupToken.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let decodedData = Data(base64Encoded: trimmed, options: .ignoreUnknownCharacters),
              let decodedString = String(data: decodedData, encoding: .utf8),
              decodedString.hasPrefix("https://") else {
            throw SimpleFINError.invalidToken
        }

        guard let url = URL(string: decodedString) else { throw SimpleFINError.invalidToken }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue(userAgent, forHTTPHeaderField: "User-Agent")
        request.timeoutInterval = 30

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw SimpleFINError.networkError("Could not reach SimpleFIN.")
        }
        guard (200...299).contains(http.statusCode) else {
            if [403, 404].contains(http.statusCode) {
                throw SimpleFINError.networkError("SimpleFIN refused the token (HTTP \(http.statusCode)). A setup token works once: if it was used before, create a new one on SimpleFIN Bridge.")
            }
            throw SimpleFINError.networkError("SimpleFIN claim failed (HTTP \(http.statusCode)).")
        }
        let accessURL = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard accessURL.hasPrefix("https://") else {
            throw SimpleFINError.networkError("SimpleFIN returned an invalid access URL.")
        }
        saveAccessURL(accessURL)
        return accessURL
    }

    // MARK: - Sync result types

    public struct SyncAccountResult: Sendable {
        public let label: String
        public let matchedAccountName: String?
        public let added: Int
        public let skipped: Int
    }

    public struct SyncSummary: Sendable {
        public let totalAdded: Int
        public let totalSkipped: Int
        public let accounts: [SyncAccountResult]
    }

    // MARK: - Payload models

    /// SimpleFIN sends monetary values as decimal strings ("-123.45"), not JSON numbers.
    public struct FlexibleDecimal: Decodable {
        public let value: Double?

        public init(from decoder: Decoder) throws {
            let single = try decoder.singleValueContainer()
            if let num = try? single.decode(Double.self) {
                value = num
            } else if let str = try? single.decode(String.self) {
                value = Double(str)
            } else {
                value = nil
            }
        }
    }

    public struct SFTransaction: Decodable {
        public let id: String?
        public let posted: TimeInterval?
        public let amount: Double?
        public let description: String?
        public let payee: String?
        public let pending: Bool?

        enum CodingKeys: String, CodingKey {
            case id, posted, description, payee, pending
            case amountRaw = "amount"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decodeIfPresent(String.self, forKey: .id)
            posted = try c.decodeIfPresent(TimeInterval.self, forKey: .posted)
            amount = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .amountRaw)?.value
            description = try c.decodeIfPresent(String.self, forKey: .description)
            payee = try c.decodeIfPresent(String.self, forKey: .payee)
            pending = try c.decodeIfPresent(Bool.self, forKey: .pending)
        }
    }

    public struct SFHolding: Decodable {
        public let symbol: String?
        public let description: String?
        public let shares: Double?
        public let market_value: Double?
        public let cost_basis: Double?
        public let purchase_price: Double?
        public let currency: String?

        enum CodingKeys: String, CodingKey {
            case symbol, description, currency
            case sharesRaw = "shares"
            case marketValueRaw = "market_value"
            case costBasisRaw = "cost_basis"
            case purchasePriceRaw = "purchase_price"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            symbol = try c.decodeIfPresent(String.self, forKey: .symbol)
            description = try c.decodeIfPresent(String.self, forKey: .description)
            currency = try c.decodeIfPresent(String.self, forKey: .currency)
            shares = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .sharesRaw)?.value
            market_value = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .marketValueRaw)?.value
            cost_basis = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .costBasisRaw)?.value
            purchase_price = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .purchasePriceRaw)?.value
        }
    }

    public struct SFAccount: Decodable {
        public let name: String?
        public let org: SFOrg?
        public let balance: Double?
        public let balanceDate: TimeInterval?
        public let transactions: [SFTransaction]?
        public let holdings: [SFHolding]?

        enum CodingKeys: String, CodingKey {
            case name, org, transactions, holdings
            case balanceRaw = "balance"
            case balanceDate = "balance-date"
        }

        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            name = try c.decodeIfPresent(String.self, forKey: .name)
            org = try c.decodeIfPresent(SFOrg.self, forKey: .org)
            balance = try c.decodeIfPresent(FlexibleDecimal.self, forKey: .balanceRaw)?.value
            balanceDate = try c.decodeIfPresent(TimeInterval.self, forKey: .balanceDate)
            transactions = try c.decodeIfPresent([SFTransaction].self, forKey: .transactions)
            holdings = try c.decodeIfPresent([SFHolding].self, forKey: .holdings)
        }
    }

    public struct SFOrg: Decodable {
        public let name: String?
    }

    public struct SFPayload: Decodable {
        public let accounts: [SFAccount]?
    }

    // MARK: - Fetch

    public static func fetchAccounts(accessURL: String, days: Int = 30) async throws -> SFPayload {
        guard let parsed = URLComponents(string: accessURL) else {
            throw SimpleFINError.networkError("Invalid SimpleFIN access URL.")
        }
        guard let baseURL = parsed.url else {
            throw SimpleFINError.networkError("Invalid SimpleFIN access URL.")
        }

        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        components.user = nil
        components.password = nil
        // The SimpleFIN API serves the data at the access URL's base + /accounts.
        let basePath = components.path.hasSuffix("/") ? String(components.path.dropLast()) : components.path
        components.path = basePath + "/accounts"
        components.queryItems = [
            URLQueryItem(name: "start-date", value: String(Int64(Date().timeIntervalSince1970) - Int64(days) * 86400))
        ]
        guard let finalURL = components.url else {
            throw SimpleFINError.networkError("Could not build SimpleFIN request URL.")
        }

        var request = URLRequest(url: finalURL)
        request.setValue(userAgent, forHTTPHeaderField: "User-Agent")
        request.timeoutInterval = 60

        if let user = parsed.user {
            let creds = "\(user):\(parsed.password ?? "")"
            let basic = Data(creds.utf8).base64EncodedString()
            request.setValue("Basic \(basic)", forHTTPHeaderField: "Authorization")
        }

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw SimpleFINError.networkError("Could not reach SimpleFIN.")
        }
        guard (200...299).contains(http.statusCode) else {
            throw SimpleFINError.networkError("SimpleFIN sync failed (HTTP \(http.statusCode)).")
        }
        return try JSONDecoder().decode(SFPayload.self, from: data)
    }

    // MARK: - Sync into ledger

    public static func sync(db: FintrackDatabase, accessURL: String, days: Int = 30) async throws -> SyncSummary {
        let payload = try await fetchAccounts(accessURL: accessURL, days: days)
        try Categorizer.seedDefaultRules(db)
        let rules = try Categorizer.loadRules(db)
        let existingAccounts = try db.listAccounts()

        var results: [SyncAccountResult] = []
        // One SimpleFIN account per local account per sync: without this, two same-bank
        // accounts can both match one local account and overwrite each other's balances.
        var claimedNames = Set<String>()

        for sf in payload.accounts ?? [] {
            let orgName = sf.org?.name ?? "?"
            let acctName = sf.name ?? "?"
            let label = "\(orgName) / \(acctName)"

            var matched = matchAccount(sf: sf, existing: existingAccounts, excluding: claimedNames)
            if matched == nil {
                // No local match (e.g. a fresh ledger): auto-create the account instead of
                // silently dropping the bank's data, since iOS has no config-file mapping step.
                let newName = uniqueAccountName(for: sf, existing: existingAccounts, claimed: claimedNames)
                let kind = guessKind(sf)
                _ = try db.getOrCreateAccount(name: newName, kind: kind)
                // Persist this SimpleFIN account's identity needles so repeat syncs match it
                // exactly instead of relying on fuzzy heuristics that can swap same-bank accounts.
                let needles = identityNeedles(for: sf)
                if !needles.isEmpty {
                    try db.run("UPDATE accounts SET institution = ? WHERE name = ?",
                               params: ["simplefin:" + needles.joined(separator: ","), newName])
                }
                matched = Account(id: 0, name: newName, institution: nil, kind: kind)
            }
            guard let resolved = matched else { continue }
            claimedNames.insert(resolved.name)

            let kind = resolved.kind
            let accountId = try db.getOrCreateAccount(name: resolved.name, kind: kind)

            let rows: [ParsedTx] = (sf.transactions ?? []).compactMap { t in
                guard let posted = t.posted, posted > 0, !(t.pending ?? false) else { return nil }
                let amountCents = Int64(((t.amount ?? 0) * 100).rounded())
                let desc = collapseSpaces(t.description ?? t.payee ?? "")
                let fitid = t.id.map { "sf:\($0)" }
                return ParsedTx(
                    date: isoDate(timeIntervalSince1970: posted),
                    amountCents: amountCents,
                    description: desc,
                    fitid: fitid
                )
            }

            let keys = Importers.dedupeKeys(account: resolved.name, rows: rows)
            var added = 0
            for (row, key) in zip(rows, keys) {
                let merchant = Categorizer.normalizeMerchant(row.description)
                let (cat, src) = Categorizer.categorize(
                    description: row.description,
                    bankCategory: nil,
                    rules: rules,
                    amountCents: row.amountCents
                )
                try db.run("""
                    INSERT OR IGNORE INTO transactions
                        (account_id, date, amount_cents, description, merchant, category, category_source, dedupe_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, params: [
                    accountId, row.date, row.amountCents, row.description,
                    merchant, cat, src, key
                ])
                added += db.changes > 0 ? 1 : 0
            }

            if let balance = sf.balance {
                let balDate = isoDate(timeIntervalSince1970: sf.balanceDate ?? Date().timeIntervalSince1970)
                var cents = Int64((balance * 100).rounded())
                if kind == .credit, cents > 0 { cents = -cents }
                try db.run("""
                    INSERT OR REPLACE INTO balances(account_id, date, balance_cents)
                    VALUES (?, ?, ?)
                """, params: [accountId, balDate, cents])
            }

            // Institution-reported holdings go straight into the SQLite holdings table,
            // which is what the Invest tab reads. When the key is present at all — even empty,
            // e.g. after the user sells their last position — replace the account's rows so
            // stale positions don't linger. Positions without a market value are skipped
            // (same as desktop parse_simplefin_holdings): cost is not a current value.
            if let sfHoldings = sf.holdings {
                let rows = sfHoldings.compactMap { h -> Holding? in
                    let symbol = (h.symbol ?? "").trimmingCharacters(in: .whitespaces).uppercased()
                    guard !symbol.isEmpty, let marketValue = h.market_value else { return nil }
                    let valueCents = Int64((marketValue * 100).rounded())
                    var priceCents: Int64?
                    if let shares = h.shares, shares > 0 {
                        priceCents = Int64((marketValue / shares * 100).rounded())
                    }
                    return Holding(
                        account: resolved.name,
                        symbol: symbol,
                        description: h.description ?? "",
                        valueCents: valueCents,
                        quantity: h.shares,
                        priceCents: priceCents,
                        costBasisCents: h.cost_basis.map { Int64(($0 * 100).rounded()) }
                    )
                }
                // Replace when the bank reports an empty list (positions were sold) or when at
                // least one position carried a market value. A nonempty report with no usable
                // values means the institution's data is incomplete — keep what we have.
                if sfHoldings.isEmpty || !rows.isEmpty {
                    try db.replaceHoldings(rows, forAccount: resolved.name)
                }
            }

            results.append(SyncAccountResult(label: label, matchedAccountName: resolved.name, added: added, skipped: rows.count - added))
        }

        _ = try Categorizer.linkTransfers(db)

        let totalAdded = results.reduce(0) { $0 + $1.added }
        let totalSkipped = results.reduce(0) { $0 + $1.skipped }
        return SyncSummary(totalAdded: totalAdded, totalSkipped: totalSkipped, accounts: results)
    }

    // MARK: - Account matching

    private static let orgAliases: [String: String] = [
        "american express": "amex", "bank of america": "bofa", "charles schwab": "schwab",
        "fidelity": "fidelity", "chase": "chase", "bilt": "bilt", "venmo": "venmo"
    ]

    private static func sfLabel(_ sf: SFAccount) -> String {
        let org = (sf.org?.name ?? "").lowercased()
        let name = (sf.name ?? "").lowercased()
        return "\(org) \(name)".trimmingCharacters(in: .whitespaces)
    }

    public static func matchAccount(sf: SFAccount, existing: [Account], excluding: Set<String> = []) -> Account? {
        let candidates = existing.filter { !excluding.contains($0.name) }
        let label = sfLabel(sf)
        let org = (sf.org?.name ?? "").lowercased()
        let digits = trailingDigits(sf.name ?? "")

        // 1) Explicit simplefin mapping on account institution field
        for acct in candidates {
            if let spec = acct.institution, spec.lowercased().hasPrefix("simplefin") {
                let needles = spec.lowercased()
                    .replacingOccurrences(of: "simplefin:", with: "")
                    .split(separator: ",")
                    .map { $0.trimmingCharacters(in: .whitespaces) }
                if !needles.isEmpty, needles.allSatisfy({ label.contains($0) }) {
                    return acct
                }
            }
        }

        // 2) Fuzzy match: org word + last digits
        let orgWord = org.split(separator: " ").first.map(String.init) ?? ""
        for acct in candidates {
            guard acct.kind != .brokerage && acct.kind != .retirement else { continue }
            let n = acct.name.lowercased()
            if !orgWord.isEmpty, n.contains(orgWord) {
                if let digits, !digits.isEmpty, n.contains(digits) {
                    return acct
                }
                if digits == nil {
                    return acct
                }
            }
        }

        // 3) Alias fallback
        if let alias = orgAliases.first(where: { org.contains($0.key) })?.value {
            for acct in candidates {
                if acct.name.lowercased().hasPrefix(alias) { return acct }
            }
        }

        return nil
    }

    public static func guessKind(_ sf: SFAccount) -> AccountKind {
        let label = sfLabel(sf)
        if label.contains("401") || label.contains("403") || label.contains(" ira") || label.contains("roth") || label.contains("retirement") || label.contains("pension") {
            return .retirement
        }
        if label.contains("savings") || label.contains("high yield") || label.contains("money market") {
            return .savings
        }
        if label.contains("credit") || label.contains("sapphire") || label.contains("freedom") || label.contains("blue cash") || label.contains("platinum") || label.contains("visa") || label.contains("mastercard") || label.contains(" card") {
            return .credit
        }
        // Explicit deposit accounts win over brokerage org names: Schwab Bank's Investor
        // Checking is a checking account even though "schwab" is a brokerage keyword.
        if label.contains("checking") || label.contains("deposit") {
            return .checking
        }
        if label.contains("brokerage") || label.contains("individual") || label.contains("investment") || label.contains("espp") || label.contains("schwab") || label.contains("fidelity") || label.contains("vanguard") || label.contains("robinhood") || label.contains("etrade") || label.contains("e*trade") {
            return .brokerage
        }
        return .checking
    }

    /// Account-number digits, mirroring desktop `_last_digits`: digits in parentheses,
    /// after "...", or standalone 4-5 digit groups — the account number is usually at the end.
    private static func trailingDigits(_ s: String) -> String? {
        let pattern = #"\((\d{3,5})\)|\.\.\.(\d{3,5})|\b(\d{4,5})\b"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return nil }
        let ns = s as NSString
        let matches = regex.matches(in: s, range: NSRange(location: 0, length: ns.length))
        for m in matches.reversed() {
            for g in 1...3 where m.range(at: g).location != NSNotFound {
                return ns.substring(with: m.range(at: g))
            }
        }
        return nil
    }

    private static func collapseSpaces(_ s: String) -> String {
        s.components(separatedBy: .whitespacesAndNewlines).filter { !$0.isEmpty }.joined(separator: " ")
    }

    private static func isoDate(timeIntervalSince1970 ts: TimeInterval) -> String {
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.timeZone = TimeZone(secondsFromGMT: 0)
        df.locale = Locale(identifier: "en_US_POSIX")
        return df.string(from: Date(timeIntervalSince1970: ts))
    }

    /// Stable identity needles for a SimpleFIN account: the org's first word plus the account
    /// number digits when present, else the full account name — mirroring desktop build_account_map.
    private static func identityNeedles(for sf: SFAccount) -> [String] {
        let org = (sf.org?.name ?? "").lowercased()
        var needles: [String] = []
        if let first = org.split(separator: " ").first, !first.isEmpty {
            needles.append(String(first))
        }
        if let digits = trailingDigits(sf.name ?? ""), !digits.isEmpty {
            needles.append(digits)
        } else {
            let name = (sf.name ?? "").lowercased().trimmingCharacters(in: .whitespaces)
            if !name.isEmpty { needles.append(name) }
        }
        return needles
    }

    /// Slugged local name for an auto-created account, e.g. "chase-sapphire-preferred".
    /// Guaranteed unique against both the existing ledger and accounts claimed earlier in this sync.
    private static func uniqueAccountName(for sf: SFAccount, existing: [Account], claimed: Set<String>) -> String {
        let org = (sf.org?.name ?? "").lowercased()
        let orgSlug = orgAliases.first(where: { org.contains($0.key) })?.value
            ?? org.split(separator: " ").first.map(String.init)
            ?? "bank"
        let nameSlug = (sf.name ?? "account").lowercased()
            .replacingOccurrences(of: #"[^a-z0-9]+"#, with: "-", options: .regularExpression)
            .trimmingCharacters(in: CharacterSet(charactersIn: "-"))
        let base = nameSlug.isEmpty ? orgSlug : "\(orgSlug)-\(nameSlug)"
        let taken = Set(existing.map(\.name)).union(claimed)
        if !taken.contains(base) { return base }
        var n = 2
        while taken.contains("\(base)-\(n)") { n += 1 }
        return "\(base)-\(n)"
    }
}
