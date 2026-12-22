import Foundation
import Security

public enum KeychainHelper {
    private static let service = "com.limiz6383.fintrack"
    private static let account = "anthropic_api_key"

    public static func saveAPIKey(_ key: String) -> Bool {
        let trimmed = key.trimmingCharacters(in: .whitespacesAndNewlines)
        deleteAPIKey()
        guard !trimmed.isEmpty, let data = trimmed.data(using: .utf8) else { return true }
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        ]
        return SecItemAdd(query as CFDictionary, nil) == errSecSuccess
    }

    public static func loadAPIKey() -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    @discardableResult
    public static func deleteAPIKey() -> Bool {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account
        ]
        let status = SecItemDelete(query as CFDictionary)
        return status == errSecSuccess || status == errSecItemNotFound
    }
}

public enum AnthropicError: Error, LocalizedError {
    case missingAPIKey
    case requestFailed(Int, String)
    case emptyResponse

    public var errorDescription: String? {
        switch self {
        case .missingAPIKey:
            return "Add your Anthropic API key in Settings to use AI Chat."
        case .requestFailed(let code, let body):
            return "Anthropic API error (\(code)): \(body)"
        case .emptyResponse:
            return "Received an empty response from Claude."
        }
    }
}

public enum AnthropicClient {
    public static func buildProfile(
        netWorth: NetWorthSummary,
        cashflow: [CashflowMonth],
        categories: [CategorySpend],
        recurring: [RecurringCharge],
        portfolio: PortfolioSummary,
        config: PortfolioConfig = PortfolioConfig(),
        notes: String
    ) -> String {
        var lines: [String] = []
        lines.append("# Personal Finance Profile (computed on-device from fintrack)")
        lines.append("Net worth: \(MoneyFormatter.format(netWorth.netWorthCents)) (Cash: \(MoneyFormatter.format(netWorth.cashCents)), Investments: \(MoneyFormatter.format(netWorth.investmentsCents)), Debt: \(MoneyFormatter.format(netWorth.debtCents)))")

        let recent = Array(cashflow.suffix(4))
        if !recent.isEmpty {
            lines.append("\n## Recent Monthly Cashflow")
            for m in recent {
                let sr = m.savingsRate.map { String(format: "%.0f%%", $0 * 100) } ?? "n/a"
                lines.append("- \(m.month): income \(MoneyFormatter.format(m.incomeCents)), spending \(MoneyFormatter.format(m.spendingCents)), net \(MoneyFormatter.format(m.netCents)) (savings rate \(sr))")
            }
        }

        if !categories.isEmpty {
            lines.append("\n## Latest Month Spending by Category")
            for c in categories.prefix(10) {
                lines.append("- \(c.category): \(MoneyFormatter.format(c.cents)) (\(Int((c.share * 100).rounded()))%)")
            }
        }

        if !recurring.isEmpty {
            lines.append("\n## Recurring Charges")
            for r in recurring.prefix(8) {
                lines.append("- \(r.merchant): \(MoneyFormatter.format(r.typicalCents)) every ~\(r.cadenceDays)d (\(MoneyFormatter.format(r.annualCents))/yr)")
            }
        }

        if !portfolio.holdings.isEmpty {
            lines.append("\n## Portfolio (\(MoneyFormatter.format(portfolio.totalCents)))")
            for h in portfolio.holdings.prefix(12) {
                let gl = h.gainLossPct.map { String(format: " (%+.1f%%)", $0 * 100) } ?? ""
                lines.append("- \(h.symbol) in \(h.account): \(MoneyFormatter.format(h.valueCents))\(gl)")
            }
            if !portfolio.targetDrift.isEmpty {
                lines.append("\n## Target Drift")
                for d in portfolio.targetDrift {
                    lines.append("- \(d.symbol): \(String(format: "%.1f%%", d.actualPct)) vs \(Int(d.targetPct))% target (\(d.outsideBand ? "OUTSIDE BAND" : "ok"))")
                }
            }
        }

        lines.append("\n## Structured Goals & Guardrails")
        if !config.primaryGoal.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            lines.append("- Primary goal: \(config.primaryGoal)")
        }
        lines.append("- Risk tolerance: \(config.riskTolerance.displayName) (\(config.horizonYears)-year horizon)")
        lines.append("- Emergency fund target: \(Int(config.emergencyFundMonths)) months of expenses")
        lines.append("- Target invest share of monthly surplus: \(Int((config.investShareOfSurplus * 100).rounded()))%")
        lines.append("- Portfolio guardrails: ±\(Int(config.rebalanceBandPP))pp rebalance band, \(Int(config.singleStockMaxPct))% single-stock cap, long-term gains only: \(config.longTermOnly ? "yes" : "no")")
        if !config.plannedExpenses.isEmpty {
            lines.append("- Planned expenses:")
            for exp in config.plannedExpenses {
                let dateSuffix = exp.targetDate.isEmpty ? "" : " (\(exp.targetDate))"
                lines.append("  - \(exp.title): \(MoneyFormatter.format(exp.amountCents))\(dateSuffix)")
            }
        }
        if !config.spendingRules.isEmpty {
            lines.append("- Personal spending rules:")
            for rule in config.spendingRules {
                lines.append("  - \(rule)")
            }
        }

        if !notes.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            lines.append("\n## User Goals & Principles (me.md)\n\(notes)")
        }

        return lines.joined(separator: "\n")
    }

    public static func ask(
        question: String,
        history: [ChatMessage],
        profile: String,
        apiKey: String
    ) async throws -> String {
        let trimmedKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedKey.isEmpty else { throw AnthropicError.missingAPIKey }

        let url = URL(string: "https://api.anthropic.com/v1/messages")!
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "content-type")
        request.setValue("2023-06-01", forHTTPHeaderField: "anthropic-version")
        request.setValue(trimmedKey, forHTTPHeaderField: "x-api-key")
        request.timeoutInterval = 30

        let systemPrompt = """
        You are fintrack's on-device personal finance and investing assistant.
        Use ONLY the user's computed numbers and written rules below. Be concise, direct, and specific with dollar amounts.
        For purchase questions, frame the price against monthly surplus, cash runway, and their stated rules, and end with a clear Buy / Wait / Skip recommendation and the deciding reason.
        Remember: informational only, not licensed financial advice.

        \(profile)
        """

        var messages: [[String: String]] = history.suffix(8).map {
            ["role": $0.role.rawValue, "content": $0.text]
        }
        messages.append(["role": "user", "content": question])

        let payload: [String: Any] = [
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 800,
            "system": systemPrompt,
            "messages": messages
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw AnthropicError.emptyResponse
        }
        guard (200...299).contains(http.statusCode) else {
            let errText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw AnthropicError.requestFailed(http.statusCode, errText)
        }

        struct ResponsePayload: Decodable {
            struct Block: Decodable { let type: String; let text: String? }
            let content: [Block]
        }
        let decoded = try JSONDecoder().decode(ResponsePayload.self, from: data)
        let reply = decoded.content.compactMap(\.text).joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !reply.isEmpty else { throw AnthropicError.emptyResponse }
        return reply
    }

    /// Batch-categorize uncategorized merchant names. Returns merchant -> category,
    /// restricted to the given category list; anything else is dropped by the caller.
    public static func categorizeMerchants(
        _ merchants: [String],
        categories: [String],
        apiKey: String
    ) async throws -> [String: String] {
        let trimmedKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedKey.isEmpty else { throw AnthropicError.missingAPIKey }
        guard !merchants.isEmpty else { return [:] }

        let url = URL(string: "https://api.anthropic.com/v1/messages")!
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "content-type")
        request.setValue("2023-06-01", forHTTPHeaderField: "anthropic-version")
        request.setValue(trimmedKey, forHTTPHeaderField: "x-api-key")
        request.timeoutInterval = 45

        let systemPrompt = """
        You categorize bank transaction merchant strings for a personal finance app.
        Pick exactly one category per merchant from this list: \(categories.joined(separator: ", ")).
        Merchant strings are noisy bank descriptors (uppercase, store numbers, city suffixes) — infer the underlying business.
        Respond with ONLY a JSON object mapping each input merchant string exactly as given to its category, no commentary.
        """

        let payload: [String: Any] = [
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 2000,
            "system": systemPrompt,
            "messages": [["role": "user", "content": merchants.joined(separator: "\n")]]
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw AnthropicError.emptyResponse }
        guard (200...299).contains(http.statusCode) else {
            let errText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw AnthropicError.requestFailed(http.statusCode, errText)
        }

        struct ResponsePayload: Decodable {
            struct Block: Decodable { let type: String; let text: String? }
            let content: [Block]
        }
        let decoded = try JSONDecoder().decode(ResponsePayload.self, from: data)
        let reply = decoded.content.compactMap(\.text).joined(separator: "\n")
        // Tolerate ```json fences around the object.
        var jsonText = reply.trimmingCharacters(in: .whitespacesAndNewlines)
        if let start = jsonText.firstIndex(of: "{"), let end = jsonText.lastIndex(of: "}"), start <= end {
            jsonText = String(jsonText[start...end])
        }
        guard let jsonData = jsonText.data(using: .utf8),
              let mapping = try? JSONDecoder().decode([String: String].self, from: jsonData) else {
            throw AnthropicError.emptyResponse
        }
        return mapping
    }

    public static func coachTurn(
        messages: [ChatMessage],
        systemPrompt: String,
        apiKey: String
    ) async throws -> String {
        let trimmedKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedKey.isEmpty else { throw AnthropicError.missingAPIKey }

        let url = URL(string: "https://api.anthropic.com/v1/messages")!
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "content-type")
        request.setValue("2023-06-01", forHTTPHeaderField: "anthropic-version")
        request.setValue(trimmedKey, forHTTPHeaderField: "x-api-key")
        request.timeoutInterval = 35

        // Anthropic Messages API requires the conversation to start with a user message.
        var wireMessages: [[String: String]] = []
        for msg in messages.suffix(16) {
            if wireMessages.isEmpty && msg.role == .assistant {
                // Fold the opening coach greeting as prior context by skipping leading assistant turn
                continue
            }
            wireMessages.append(["role": msg.role.rawValue, "content": msg.text])
        }
        if wireMessages.isEmpty {
            wireMessages.append(["role": "user", "content": "Hi, please help me clarify my financial goals."])
        }

        let payload: [String: Any] = [
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 1200,
            "system": systemPrompt,
            "messages": wireMessages
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: payload)

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw AnthropicError.emptyResponse
        }
        guard (200...299).contains(http.statusCode) else {
            let errText = String(data: data, encoding: .utf8) ?? "HTTP \(http.statusCode)"
            throw AnthropicError.requestFailed(http.statusCode, errText)
        }

        struct ResponsePayload: Decodable {
            struct Block: Decodable { let type: String; let text: String? }
            let content: [Block]
        }
        let decoded = try JSONDecoder().decode(ResponsePayload.self, from: data)
        let reply = decoded.content.compactMap(\.text).joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !reply.isEmpty else { throw AnthropicError.emptyResponse }
        return reply
    }
}
