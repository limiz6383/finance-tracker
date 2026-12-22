import CryptoKit
import Foundation
import Security

public enum SnapTradeError: Error, LocalizedError {
    case notConfigured
    case networkError(String)
    case invalidKeys(String)

    public var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "SnapTrade isn't set up. Enter your client ID and consumer key in Settings."
        case .networkError(let msg):
            return msg
        case .invalidKeys(let msg):
            return msg
        }
    }
}

public enum SnapTradeClient {
    private static let base = "https://api.snaptrade.com"
    private static let api = "/api/v1"
    private static let userAgent = "fintrack-ios/1.0"

    private static let keychainService = "com.limiz6383.fintrack.snaptrade"
    private static let keychainAccount = "credentials"

    public struct Credentials: Codable, Sendable {
        public var clientId: String
        public var consumerKey: String
        public var userId: String?     // commercial keys only
        public var userSecret: String?  // commercial keys only

        public var isValid: Bool {
            !clientId.isEmpty && !consumerKey.isEmpty
        }
    }

    public struct SyncResult: Sendable {
        public let account: String
        public let count: Int
    }

    // MARK: - Keychain storage

    public static func saveCredentials(_ creds: Credentials) {
        deleteCredentials()
        guard let data = try? JSONEncoder().encode(creds) else { return }
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        ]
        SecItemAdd(query as CFDictionary, nil)
    }

    public static func loadCredentials() -> Credentials? {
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
        return try? JSONDecoder().decode(Credentials.self, from: data)
    }

    public static func deleteCredentials() {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount
        ]
        SecItemDelete(query as CFDictionary)
    }

    // MARK: - Signing

    public static func sign(consumerKey: String, path: String, query: String, body: [String: Any]?) -> String {
        // SnapTrade's documented canonical form always carries content — null for bodyless requests.
        let payload: [String: Any] = ["content": body ?? NSNull(), "path": path, "query": query]
        guard let data = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys, .withoutEscapingSlashes]) else {
            return ""
        }
        guard let canonical = String(data: data, encoding: .utf8) else { return "" }
        let digest = HMAC<SHA256>.authenticationCode(
            for: Data(canonical.utf8),
            using: SymmetricKey(data: Data(consumerKey.utf8))
        )
        return Data(digest).base64EncodedString()
    }

    // MARK: - Request

    private static func makeRequest(
        creds: Credentials,
        method: String,
        path: String,
        params: [String: Any] = [:],
        body: [String: Any]? = nil
    ) throws -> URLRequest {
        var queryParts: [(String, String)] = [
            ("clientId", creds.clientId),
            ("timestamp", String(Int(Date().timeIntervalSince1970)))
        ]
        if let userId = creds.userId, !userId.isEmpty {
            queryParts.append(("userId", userId))
        }
        if let userSecret = creds.userSecret, !userSecret.isEmpty {
            queryParts.append(("userSecret", userSecret))
        }
        for (k, v) in params {
            queryParts.append((k, String(describing: v)))
        }
        let query = queryParts.map { "\($0.0)=\(percentEncode($0.1))" }.joined(separator: "&")

        guard let url = URL(string: "\(base)\(api)\(path)?\(query)") else {
            throw SnapTradeError.networkError("Could not build SnapTrade URL.")
        }

        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue(userAgent, forHTTPHeaderField: "User-Agent")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue(sign(consumerKey: creds.consumerKey, path: "\(api)\(path)", query: query, body: body), forHTTPHeaderField: "Signature")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body, options: [])
        }
        request.timeoutInterval = 60
        return request
    }

    private static func percentEncode(_ s: String) -> String {
        s.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? s
    }

    // MARK: - API calls

    public static func validateAndSave(creds: Credentials) async throws {
        let request = try makeRequest(creds: creds, method: "GET", path: "/accounts")
        let (_, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw SnapTradeError.networkError("Could not reach SnapTrade.")
        }
        guard (200...299).contains(http.statusCode) else {
            let hint: String
            switch http.statusCode {
            case 401, 403: hint = "Check the client ID and consumer key."
            case 410: hint = "SnapTrade has retired this endpoint; update fintrack or use Fidelity positions CSV."
            case 503: hint = "The brokerage is still syncing; try again in a minute."
            default: hint = ""
            }
            throw SnapTradeError.invalidKeys("SnapTrade returned HTTP \(http.statusCode). \(hint)")
        }
        saveCredentials(creds)
    }

    private struct AccountListItem: Decodable {
        let id: String?
        let institution_name: String?
        let name: String?
        let number: String?
        let meta: [String: String]?
    }

    /// SnapTrade sends currency either as a plain string ("USD") or an object ({"code": "USD"}).
    private struct FlexibleCurrency: Decodable {
        let code: String?

        init(from decoder: Decoder) throws {
            if let single = try? decoder.singleValueContainer() {
                if let str = try? single.decode(String.self) {
                    code = str
                    return
                }
                if let obj = try? single.decode([String: String].self) {
                    code = obj["code"]
                    return
                }
            }
            code = nil
        }
    }

    private struct PositionItem: Decodable {
        let units: Double?
        let price: Double?
        let average_purchase_price: Double?
        let instrument: Instrument?
        let currency: FlexibleCurrency?

        struct Instrument: Decodable {
            let raw_symbol: String?
            let symbol: String?
            let description: String?
            let kind: String?
            let currency: FlexibleCurrency?
        }
    }

    private struct PositionsResponse: Decodable {
        let results: [PositionItem]?
    }

    private struct BalanceItem: Decodable {
        let cash: Double?
    }

    public static func fetchHoldings(creds: Credentials) async throws -> [(account: String, holdings: [Holding], acquired: [String: String])] {
        // List accounts
        var request = try makeRequest(creds: creds, method: "GET", path: "/accounts")
        var (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            throw SnapTradeError.networkError("SnapTrade /accounts failed (HTTP \(String(describing: (response as? HTTPURLResponse)?.statusCode))).")
        }
        let accounts = try JSONDecoder().decode([AccountListItem].self, from: data)

        var out: [(String, [Holding], [String: String])] = []

        for acct in accounts {
            guard let accountId = acct.id else { continue }

            // Positions. A failure here must propagate: treating it as an empty list would make
            // sync erase this account's saved holdings (matches desktop behavior).
            request = try makeRequest(creds: creds, method: "GET", path: "/accounts/\(accountId)/positions/all")
            (data, response) = try await URLSession.shared.data(for: request)
            guard let posHTTP = response as? HTTPURLResponse, (200...299).contains(posHTTP.statusCode) else {
                throw SnapTradeError.networkError("SnapTrade positions failed for \(accountLabel(acct)) (HTTP \(String(describing: (response as? HTTPURLResponse)?.statusCode))). Saved holdings were kept.")
            }
            guard let positionsResp = try? JSONDecoder().decode(PositionsResponse.self, from: data) else {
                throw SnapTradeError.networkError("Could not decode SnapTrade positions for \(accountLabel(acct)). Saved holdings were kept.")
            }
            let positions = positionsResp.results ?? []

            var holdings: [Holding] = []
            for p in positions {
                guard let inst = p.instrument else { continue }
                guard inst.kind == nil || ["stock", "etf", "mutualfund", "cef", "adr", "other"].contains(inst.kind ?? "") else { continue }
                let ticker = (inst.raw_symbol ?? inst.symbol ?? "").trimmingCharacters(in: .whitespaces).uppercased()
                guard !ticker.isEmpty,
                      let units = p.units, units > 0,
                      let price = p.price else { continue }

                let avgCost = p.average_purchase_price
                let currency = p.currency?.code ?? inst.currency?.code
                let marketValue = Int64((units * price * 100).rounded())
                let costBasis = avgCost.map { Int64((units * $0 * 100).rounded()) }

                holdings.append(Holding(
                    account: accountLabel(acct),
                    symbol: ticker,
                    description: inst.description ?? "",
                    valueCents: marketValue,
                    quantity: units,
                    priceCents: Int64((price * 100).rounded()),
                    costBasisCents: costBasis
                ))
            }

            // Cash balance
            request = try makeRequest(creds: creds, method: "GET", path: "/accounts/\(accountId)/balances")
            (data, response) = try await URLSession.shared.data(for: request)
            if let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) {
                if let bals = try? JSONDecoder().decode([BalanceItem].self, from: data) {
                    let totalCash = bals.compactMap(\.cash).reduce(0, +)
                    if totalCash > 0 {
                        holdings.append(Holding(
                            account: accountLabel(acct),
                            symbol: "CASH",
                            description: "Cash",
                            valueCents: Int64((totalCash * 100).rounded()),
                            quantity: nil,
                            priceCents: nil,
                            costBasisCents: nil
                        ))
                    }
                }
            }

            // Acquired dates (FIFO from activities) — best-effort
            let acquired = (try? await fetchAcquiredDates(creds: creds, accountId: accountId)) ?? [:]

            out.append((accountLabel(acct), holdings, acquired))
        }
        return out
    }

    private static func accountLabel(_ acct: AccountListItem) -> String {
        let parts: [String] = [
            acct.institution_name,
            acct.name ?? acct.meta?["type"],
            acct.number.map { "...\($0.suffix(4))" }
        ].compactMap { $0 }
        return parts.isEmpty ? (acct.id ?? "unknown") : parts.joined(separator: " ")
    }

    private struct ActivitiesResponse: Decodable {
        let data: [ActivityItem]?
    }

    private struct ActivityItem: Decodable {
        let symbol: String?
        let trade_date: String?
        let settlement_date: String?
        let units: Double?
        let type: String?
    }

    private static func fetchAcquiredDates(creds: Credentials, accountId: String) async throws -> [String: String] {
        var request = try makeRequest(
            creds: creds,
            method: "GET",
            path: "/accounts/\(accountId)/activities",
            params: ["startDate": "2000-01-01", "endDate": isoToday()]
        )
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else { return [:] }
        guard let decoded = try? JSONDecoder().decode(ActivitiesResponse.self, from: data) else { return [:] }
        return acquiredDates(rows: decoded.data ?? [])
    }

    private static func acquiredDates(rows: [ActivityItem]) -> [String: String] {
        var lots: [String: [(date: String, units: Double)]] = [:]
        var ordered: [(date: String, sym: String, kind: String, units: Double)] = []

        for a in rows {
            let sym = (a.symbol ?? "").trimmingCharacters(in: .whitespaces).uppercased()
            let day = (a.trade_date ?? a.settlement_date ?? "").prefix(10)
            guard let units = a.units, units > 0,
                  let kind = a.type?.uppercased(),
                  !sym.isEmpty,
                  String(day).count == 10,
                  let range = String(day).range(of: #"^\d{4}-\d{2}-\d{2}$"#, options: .regularExpression) else { continue }
            ordered.append((String(day), sym, kind, abs(units)))
        }

        for (day, sym, kind, units) in ordered.sorted(by: { $0.date < $1.date }) {
            var q = lots[sym, default: []]
            if ["BUY", "REI", "STOCK_DIVIDEND", "TRANSFER_IN", "AWARD"].contains(kind) {
                q.append((day, units))
            } else if ["SELL", "TRANSFER_OUT"].contains(kind) {
                var remaining = units
                while remaining > 1e-9 && !q.isEmpty {
                    let take = min(remaining, q[0].units)
                    q[0].units -= take
                    remaining -= take
                    if q[0].units <= 1e-9 {
                        q.removeFirst()
                    }
                }
            }
            lots[sym] = q
        }
        return lots.compactMapValues { $0.first?.date }
    }

    // MARK: - Sync into fintrack holdings table

    public static func sync(db: FintrackDatabase, creds: Credentials) async throws -> [SyncResult] {
        guard creds.isValid else { throw SnapTradeError.notConfigured }

        let allAccounts = try await fetchHoldings(creds: creds)
        guard !allAccounts.isEmpty else {
            throw SnapTradeError.networkError("No brokerage accounts connected in SnapTrade yet. Connect Fidelity in your SnapTrade dashboard first.")
        }

        var results: [SyncResult] = []

        for (accountLabel, holdings, _) in allAccounts {
            try db.replaceHoldings(holdings, forAccount: accountLabel)
            results.append(SyncResult(account: accountLabel, count: holdings.count))
        }

        return results
    }

    public static func connectURL(creds: Credentials) async throws -> String {
        let body: [String: Any] = ["connectionType": "read", "broker": "FIDELITY"]
        let request = try makeRequest(creds: creds, method: "POST", path: "/snapTrade/login", body: body)
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            throw SnapTradeError.networkError("SnapTrade login failed (HTTP \(String(describing: (response as? HTTPURLResponse)?.statusCode))).")
        }
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let redirectURI = json["redirectURI"] as? String ?? json["redirect_uri"] as? String ?? json["loginRedirectURI"] as? String,
              redirectURI.hasPrefix("https://") else {
            throw SnapTradeError.networkError("SnapTrade didn't return a connection link.")
        }
        return redirectURI
    }

    private static func isoToday() -> String {
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.locale = Locale(identifier: "en_US_POSIX")
        return df.string(from: Date())
    }
}
