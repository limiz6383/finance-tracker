import Foundation

public enum MeTemplate {
    public static let starterMarkdown = """
    ## Life right now
    - Where I live, who with, rent situation:
    - Work and pay schedule (paydays, bonus timing, equity vesting):
    - Anything unusual (moving soon, supporting family, visa):

    ## Goals
    - Next 12 months:
    - 3 to 5 years:
    - Long term:

    ## Investing
    - Age, risk tolerance, how I feel about big drops:
    - Themes or sectors I want exposure to, and anything I never want to own:
    - How much of my spare money I want invested vs kept for spending:

    ## How I like to spend
    - Things I happily spend on:
    - Things I want to spend less on:
    - Upcoming planned expenses (trips, gifts, big purchases) with rough dates and amounts:

    ## Rules I want to hold myself to
    - e.g. Wait 48 hours before any non-essential purchase over $200
    - e.g. Emergency fund target:

    ## Cards and points
    - Which card for what:
    """
}

public struct CoachPlanExpense: Codable, Equatable, Hashable, Sendable {
    public var title: String
    public var targetDate: String
    public var amountDollars: Double

    public init(title: String, targetDate: String = "", amountDollars: Double) {
        self.title = title
        self.targetDate = targetDate
        self.amountDollars = amountDollars
    }

    public func toPlannedExpense() -> PlannedExpense {
        PlannedExpense(
            title: title,
            targetDate: targetDate,
            amountCents: Int64((max(0, amountDollars) * 100.0).rounded())
        )
    }
}

public struct CoachPlan: Codable, Equatable, Sendable {
    public var summary: String
    public var primaryGoal: String
    public var riskTolerance: RiskTolerance
    public var horizonYears: Int
    public var emergencyFundMonths: Double
    public var investShareOfSurplus: Double
    public var singleStockMaxPct: Double
    public var rebalanceBandPP: Double
    public var longTermOnly: Bool
    public var plannedExpenses: [CoachPlanExpense]
    public var spendingRules: [String]
    public var meMarkdown: String

    public init(
        summary: String = "",
        primaryGoal: String,
        riskTolerance: RiskTolerance = .moderate,
        horizonYears: Int = 15,
        emergencyFundMonths: Double = 6.0,
        investShareOfSurplus: Double = 0.5,
        singleStockMaxPct: Double = 10.0,
        rebalanceBandPP: Double = 5.0,
        longTermOnly: Bool = true,
        plannedExpenses: [CoachPlanExpense] = [],
        spendingRules: [String] = [],
        meMarkdown: String
    ) {
        self.summary = summary
        self.primaryGoal = primaryGoal
        self.riskTolerance = riskTolerance
        self.horizonYears = horizonYears
        self.emergencyFundMonths = emergencyFundMonths
        self.investShareOfSurplus = investShareOfSurplus
        self.singleStockMaxPct = singleStockMaxPct
        self.rebalanceBandPP = rebalanceBandPP
        self.longTermOnly = longTermOnly
        self.plannedExpenses = plannedExpenses
        self.spendingRules = spendingRules
        self.meMarkdown = meMarkdown
    }

    private enum CodingKeys: String, CodingKey {
        case summary, primaryGoal, riskTolerance, horizonYears, emergencyFundMonths
        case investShareOfSurplus, singleStockMaxPct, rebalanceBandPP, longTermOnly
        case plannedExpenses, spendingRules, meMarkdown
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        self.primaryGoal = try c.decodeIfPresent(String.self, forKey: .primaryGoal) ?? ""
        if let rawRisk = try c.decodeIfPresent(String.self, forKey: .riskTolerance),
           let parsed = RiskTolerance(rawValue: rawRisk.lowercased()) {
            self.riskTolerance = parsed
        } else {
            self.riskTolerance = .moderate
        }
        self.horizonYears = max(1, min(60, try c.decodeIfPresent(Int.self, forKey: .horizonYears) ?? 15))
        self.emergencyFundMonths = max(1, min(24, try c.decodeIfPresent(Double.self, forKey: .emergencyFundMonths) ?? 6.0))
        let rawShare = try c.decodeIfPresent(Double.self, forKey: .investShareOfSurplus) ?? 0.5
        self.investShareOfSurplus = rawShare > 1.0 ? min(1.0, rawShare / 100.0) : max(0.0, rawShare)
        self.singleStockMaxPct = max(1, min(100, try c.decodeIfPresent(Double.self, forKey: .singleStockMaxPct) ?? 10.0))
        self.rebalanceBandPP = max(1, min(25, try c.decodeIfPresent(Double.self, forKey: .rebalanceBandPP) ?? 5.0))
        self.longTermOnly = try c.decodeIfPresent(Bool.self, forKey: .longTermOnly) ?? true
        self.plannedExpenses = try c.decodeIfPresent([CoachPlanExpense].self, forKey: .plannedExpenses) ?? []
        self.spendingRules = try c.decodeIfPresent([String].self, forKey: .spendingRules) ?? []
        self.meMarkdown = try c.decodeIfPresent(String.self, forKey: .meMarkdown) ?? ""
    }

    /// Merges the coach's structured plan onto an existing `PortfolioConfig` while preserving any
    /// manually configured ticker targets and asset class labels.
    public func applying(to existing: PortfolioConfig) -> PortfolioConfig {
        var updated = existing
        updated.primaryGoal = primaryGoal.trimmingCharacters(in: .whitespacesAndNewlines)
        updated.riskTolerance = riskTolerance
        updated.horizonYears = horizonYears
        updated.emergencyFundMonths = emergencyFundMonths
        updated.investShareOfSurplus = investShareOfSurplus
        updated.singleStockMaxPct = singleStockMaxPct
        updated.rebalanceBandPP = rebalanceBandPP
        updated.longTermOnly = longTermOnly
        updated.plannedExpenses = plannedExpenses
            .filter { !$0.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && $0.amountDollars > 0 }
            .map { $0.toPlannedExpense() }
        updated.spendingRules = spendingRules
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return updated
    }
}

public struct CoachTurnResponse: Equatable, Sendable {
    public let visibleMessage: String
    public let extractedPlan: CoachPlan?

    public init(visibleMessage: String, extractedPlan: CoachPlan?) {
        self.visibleMessage = visibleMessage
        self.extractedPlan = extractedPlan
    }
}

public enum GoalCoachEngine {
    // MARK: - AI Financial Coach Prompt & Parsing

    public static func openingMessage(hasFinancialData: Bool, netWorthSummary: String?) -> String {
        if hasFinancialData, let nw = netWorthSummary, !nw.isEmpty {
            return """
            Hi! I'm your fintrack Financial Coach. I can see your current snapshot (\(nw)), and I'd love to spend 2 minutes learning what you're aiming for so your insights, cash buffer, and advice actually fit your life.

            To start: what's the #1 financial goal on your mind right now?
            """
        }
        return """
        Hi! I'm your fintrack Financial Coach. Let's take 2 minutes to map out your financial goals and guardrails so fintrack can tailor your cash buffer, next steps, and advice to you.

        To start: what's the #1 financial goal on your mind right now?
        """
    }

    public static let openingSuggestions: [String] = [
        "Build a solid emergency fund first",
        "Grow long-term investments steadily",
        "Save for a big purchase in 1–3 years",
        "Pay down debt and simplify spending"
    ]

    public static func systemPrompt(
        financialSnapshot: String,
        existingNotes: String,
        existingConfig: PortfolioConfig,
        readyToWrapUp: Bool
    ) -> String {
        var contextLines: [String] = []
        contextLines.append("## User's Current Financial Snapshot")
        contextLines.append(financialSnapshot.isEmpty ? "No accounts synced yet." : financialSnapshot)

        if existingConfig.isConfigured {
            contextLines.append("\n## Existing Structured Settings")
            if !existingConfig.primaryGoal.isEmpty {
                contextLines.append("- Primary goal: \(existingConfig.primaryGoal)")
            }
            contextLines.append("- Risk tolerance: \(existingConfig.riskTolerance.displayName), horizon: \(existingConfig.horizonYears) years")
            contextLines.append("- Emergency fund target: \(Int(existingConfig.emergencyFundMonths)) months")
            contextLines.append("- Invest share of surplus: \(Int((existingConfig.investShareOfSurplus * 100).rounded()))%")
        }

        if !existingNotes.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            contextLines.append("\n## Existing me.md Notes\n\(existingNotes)")
        }

        let wrapUpInstruction = readyToWrapUp
            ? "The user is ready to finalize. Summarize what you heard in 2-3 warm, clear sentences and IMMEDIATELY include the `<coach_plan>...</coach_plan>` JSON block at the end of this reply."
            : "Once you have enough clarity (usually after 4 to 6 user replies) — or if the user asks to wrap up — summarize their plan briefly in prose and append a `<coach_plan>...</coach_plan>` JSON block."

        return """
        You are fintrack's Financial Coach conducting a friendly, sharp onboarding conversation to uncover the user's real financial goals and context.

        Style rules:
        - Be warm, concise, and practical. Keep each message to 2–3 short sentences.
        - Ask ONE focused question at a time. Never dump a questionnaire.
        - Reference their actual numbers from the snapshot when helpful (e.g., cash runway, savings rate, debt) without being judgmental.
        - Cover these areas naturally across 4–6 turns:
          1. Their primary financial goal right now (and timeline).
          2. Life & cash-flow context (living situation, pay cadence, or big changes ahead).
          3. Upcoming planned expenses in the next 1–2 years (trips, move, tuition, big purchases with rough dates and amounts).
          4. Safety net & risk comfort (months of emergency fund they want, how they feel about 20–30% market drops, investing horizon).
          5. Monthly surplus split (% to invest vs keep for spending/goals) and any personal spending or investing rules they want to hold themselves to.
        - Informational only; never claim to be a licensed financial adviser.

        \(wrapUpInstruction)

        When emitting the plan, append it at the very end using this exact XML tag and valid JSON schema:
        <coach_plan>
        {
          "summary": "1-2 sentence synthesis of their goal and strategy",
          "primaryGoal": "Short headline goal",
          "riskTolerance": "conservative | moderate | growth | aggressive",
          "horizonYears": 15,
          "emergencyFundMonths": 6,
          "investShareOfSurplus": 0.5,
          "singleStockMaxPct": 10,
          "rebalanceBandPP": 5,
          "longTermOnly": true,
          "plannedExpenses": [
            {"title": "Japan trip", "targetDate": "2027-04", "amountDollars": 3500}
          ],
          "spendingRules": [
            "Wait 48 hours before any non-essential purchase over $200"
          ],
          "meMarkdown": "## Life right now\\n- ...\\n\\n## Goals\\n- ...\\n\\n## Investing\\n- ...\\n\\n## Rules I want to hold myself to\\n- ..."
        }
        </coach_plan>

        \(contextLines.joined(separator: "\n"))
        """
    }

    public static func parseAIResponse(_ raw: String) -> CoachTurnResponse {
        let openTag = "<coach_plan>"
        let closeTag = "</coach_plan>"
        guard let startRange = raw.range(of: openTag),
              let endRange = raw.range(of: closeTag, range: startRange.upperBound..<raw.endIndex) else {
            return CoachTurnResponse(
                visibleMessage: raw.trimmingCharacters(in: .whitespacesAndNewlines),
                extractedPlan: nil
            )
        }

        let before = String(raw[..<startRange.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
        let after = String(raw[endRange.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
        let visible = [before, after].filter { !$0.isEmpty }.joined(separator: "\n\n")

        var jsonText = String(raw[startRange.upperBound..<endRange.lowerBound])
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if jsonText.hasPrefix("```") {
            let lines = jsonText.components(separatedBy: .newlines)
            let stripped = lines.dropFirst().dropLast(lines.last?.trimmingCharacters(in: .whitespaces).hasPrefix("```") == true ? 1 : 0)
            jsonText = stripped.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
        }

        var plan: CoachPlan?
        if let data = jsonText.data(using: .utf8) {
            plan = try? JSONDecoder().decode(CoachPlan.self, from: data)
        }

        let fallbackVisible = visible.isEmpty
            ? "Here's the financial plan I put together from our conversation. Review it below and save whenever it looks right."
            : visible

        return CoachTurnResponse(visibleMessage: fallbackVisible, extractedPlan: plan)
    }

    // MARK: - Guided Offline Financial Coach

    public enum GuidedStep: Int, CaseIterable, Sendable {
        case primaryGoal = 0
        case lifeContext
        case plannedExpenses
        case safetyAndRisk
        case surplusSplit
        case personalRules
        case complete

        public var suggestions: [String] {
            switch self {
            case .primaryGoal:
                return GoalCoachEngine.openingSuggestions
            case .lifeContext:
                return [
                    "Salaried, paid twice a month, renting",
                    "Salaried + RSUs/bonus, renting",
                    "Variable/freelance income",
                    "Skip for now"
                ]
            case .plannedExpenses:
                return [
                    "None planned in the next year",
                    "Vacation ~$3,000 in 6 months",
                    "Moving / home fund ~$10,000 in 12 months"
                ]
            case .safetyAndRisk:
                return [
                    "6 months cash, Growth (15+ yr, OK with drops)",
                    "6 months cash, Moderate (balanced)",
                    "3 months cash, Aggressive (25+ yr)",
                    "9 months cash, Conservative (low swings)"
                ]
            case .surplusSplit:
                return [
                    "Invest 50%, keep 50%",
                    "Invest 75%, keep 25%",
                    "Invest 25%, keep 75%",
                    "Invest 90%, keep 10%"
                ]
            case .personalRules:
                return [
                    "Wait 48h on purchases over $200; hold gains 1+ year",
                    "Keep it simple: broad index funds, few trades",
                    "No strict rules yet"
                ]
            case .complete:
                return []
            }
        }
    }

    public struct GuidedSession: Sendable {
        public var step: GuidedStep = .primaryGoal
        public var primaryGoalAnswer: String = ""
        public var lifeContextAnswer: String = ""
        public var plannedExpensesAnswer: String = ""
        public var safetyAndRiskAnswer: String = ""
        public var surplusSplitAnswer: String = ""
        public var personalRulesAnswer: String = ""

        public init() {}

        public mutating func advance(with answer: String) -> CoachTurnResponse {
            let trimmed = answer.trimmingCharacters(in: .whitespacesAndNewlines)
            switch step {
            case .primaryGoal:
                primaryGoalAnswer = trimmed
                step = .lifeContext
                return CoachTurnResponse(
                    visibleMessage: "Got it — focusing on \"\(trimmed)\" gives us a clear north star. Next, what does your day-to-day setup look like (rent/living situation, pay cadence, or any bonuses/equity)?",
                    extractedPlan: nil
                )
            case .lifeContext:
                lifeContextAnswer = trimmed
                step = .plannedExpenses
                return CoachTurnResponse(
                    visibleMessage: "Helpful context. Do you have any larger planned expenses coming up in the next 1–2 years (a trip, move, car, wedding, tuition) with rough amounts and timing? I'll keep that cash out of your investable surplus.",
                    extractedPlan: nil
                )
            case .plannedExpenses:
                plannedExpensesAnswer = trimmed
                step = .safetyAndRisk
                return CoachTurnResponse(
                    visibleMessage: "Now for your safety net and investing comfort: how many months of expenses do you want in cash, and how do you feel about market swings (Conservative, Moderate, Growth, or Aggressive)?",
                    extractedPlan: nil
                )
            case .safetyAndRisk:
                safetyAndRiskAnswer = trimmed
                step = .surplusSplit
                return CoachTurnResponse(
                    visibleMessage: "When you have leftover money at the end of a month, roughly what share do you want to invest versus keep for spending or short-term goals?",
                    extractedPlan: nil
                )
            case .surplusSplit:
                surplusSplitAnswer = trimmed
                step = .personalRules
                return CoachTurnResponse(
                    visibleMessage: "Last question: are there any personal spending or investing rules you want fintrack to hold you to (for example, waiting 48 hours on purchases over $200, or only selling gains after a year)?",
                    extractedPlan: nil
                )
            case .personalRules, .complete:
                personalRulesAnswer = trimmed
                step = .complete
                let plan = synthesizePlan()
                return CoachTurnResponse(
                    visibleMessage: "All set! I've turned our chat into your personalized financial profile and rules. Review the summary below and tap Save whenever it looks right.",
                    extractedPlan: plan
                )
            }
        }

        public func synthesizePlan() -> CoachPlan {
            let goal = primaryGoalAnswer.isEmpty ? "Build long-term financial stability" : primaryGoalAnswer
            let months = GoalCoachEngine.parseEmergencyMonths(from: safetyAndRiskAnswer) ?? 6.0
            let risk = GoalCoachEngine.parseRiskTolerance(from: safetyAndRiskAnswer)
            let horizon = GoalCoachEngine.parseHorizonYears(from: safetyAndRiskAnswer, defaultFor: risk)
            let surplusShare = GoalCoachEngine.parseSurplusShare(from: surplusSplitAnswer) ?? 0.5
            let expenses = GoalCoachEngine.parsePlannedExpenses(from: plannedExpensesAnswer)
            let rules = GoalCoachEngine.parseRules(from: personalRulesAnswer)
            let longTermOnly = !personalRulesAnswer.lowercased().contains("short-term")

            var md: [String] = []
            md.append("## Life right now")
            if !lifeContextAnswer.isEmpty && !lifeContextAnswer.lowercased().hasPrefix("skip") {
                md.append("- \(lifeContextAnswer)")
            } else {
                md.append("- (Add living situation and pay schedule here)")
            }

            md.append("\n## Goals")
            md.append("- Primary focus: \(goal)")
            md.append("- Investing horizon: ~\(horizon) years")

            md.append("\n## Investing")
            md.append("- Risk tolerance: \(risk.displayName) (\(risk.subtitle))")
            md.append("- Target investing share of monthly surplus: \(Int((surplusShare * 100).rounded()))%")
            if longTermOnly {
                md.append("- Prefer long-term holdings (avoid short-term capital gains when possible)")
            }

            if !expenses.isEmpty {
                md.append("\n## Upcoming planned expenses")
                for e in expenses {
                    let datePart = e.targetDate.isEmpty ? "" : " (\(e.targetDate))"
                    md.append("- \(e.title): \(MoneyFormatter.format(e.toPlannedExpense().amountCents))\(datePart)")
                }
            }

            md.append("\n## Rules I want to hold myself to")
            md.append("- Keep \(Int(months)) months of expenses in cash as an emergency fund.")
            for rule in rules {
                md.append("- \(rule)")
            }

            let summary = "Goal: \(goal). \(Int(months))-month emergency fund, \(risk.displayName.lowercased()) risk (\(horizon)yr horizon), investing \(Int((surplusShare * 100).rounded()))% of monthly surplus."

            return CoachPlan(
                summary: summary,
                primaryGoal: goal,
                riskTolerance: risk,
                horizonYears: horizon,
                emergencyFundMonths: months,
                investShareOfSurplus: surplusShare,
                singleStockMaxPct: risk == .conservative ? 5.0 : 10.0,
                rebalanceBandPP: 5.0,
                longTermOnly: longTermOnly,
                plannedExpenses: expenses,
                spendingRules: rules,
                meMarkdown: md.joined(separator: "\n")
            )
        }
    }

    // MARK: - Lightweight Natural Language Parsers (for Guided Mode)

    public static func parseEmergencyMonths(from text: String) -> Double? {
        let pattern = #"(\d+(?:\.\d+)?)\s*(?:-|\s)?(?:months?|mos?\b)"#
        guard let regex = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let range = Range(match.range(at: 1), in: text),
              let value = Double(text[range]) else {
            return nil
        }
        return max(1, min(24, value))
    }

    public static func parseRiskTolerance(from text: String) -> RiskTolerance {
        let lower = text.lowercased()
        if lower.contains("aggressive") || lower.contains("very high") || lower.contains("max growth") {
            return .aggressive
        }
        if lower.contains("growth") || lower.contains("high") || lower.contains("ok with drops") {
            return .growth
        }
        if lower.contains("conservative") || lower.contains("low") || lower.contains("safe") || lower.contains("capital preservation") {
            return .conservative
        }
        return .moderate
    }

    public static func parseHorizonYears(from text: String, defaultFor risk: RiskTolerance) -> Int {
        let pattern = #"(\d+)\+?\s*(?:-|\s)?(?:years?|yrs?\b)"#
        if let regex = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive),
           let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
           let range = Range(match.range(at: 1), in: text),
           let years = Int(text[range]) {
            return max(1, min(50, years))
        }
        switch risk {
        case .conservative: return 5
        case .moderate: return 10
        case .growth: return 20
        case .aggressive: return 30
        }
    }

    public static func parseSurplusShare(from text: String) -> Double? {
        // "Keep 75%, invest 25%" — the investing share is the one tied to "invest",
        // not the first percentage in the sentence.
        let investPattern = #"invest[a-z]*\D{0,20}?(\d{1,3})\s*%|(\d{1,3})\s*%\D{0,20}?invest"#
        if let regex = try? NSRegularExpression(pattern: investPattern, options: .caseInsensitive),
           let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) {
            for group in [1, 2] {
                if let range = Range(match.range(at: group), in: text), let pct = Double(text[range]) {
                    return max(0, min(1, pct / 100.0))
                }
            }
        }
        let pattern = #"(\d{1,3})\s*%"#
        guard let regex = try? NSRegularExpression(pattern: pattern),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let range = Range(match.range(at: 1), in: text),
              let pct = Double(text[range]) else {
            return nil
        }
        return max(0, min(1, pct / 100.0))
    }

    public static func parsePlannedExpenses(from text: String) -> [CoachPlanExpense] {
        let lower = text.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        if lower.isEmpty || lower.hasPrefix("none") || lower == "no" || lower == "n/a" || lower.hasPrefix("nothing") {
            return []
        }

        // Split multiple items on newlines or semicolons
        let segments = text
            .components(separatedBy: CharacterSet(charactersIn: "\n;"))
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }

        let dollarRegex = try? NSRegularExpression(pattern: #"\$\s*([\d,]+(?:\.\d{1,2})?)\s*([kK])?"#)
        let isoDateRegex = try? NSRegularExpression(pattern: #"\b(20\d{2}-\d{2}(?:-\d{2})?)\b"#)

        var results: [CoachPlanExpense] = []
        for seg in segments {
            let nsRange = NSRange(seg.startIndex..., in: seg)
            var amount: Double = 0
            if let m = dollarRegex?.firstMatch(in: seg, range: nsRange),
               let numRange = Range(m.range(at: 1), in: seg) {
                let rawNum = seg[numRange].replacingOccurrences(of: ",", with: "")
                if let val = Double(rawNum) {
                    let hasK = m.range(at: 2).location != NSNotFound
                    amount = hasK ? val * 1000.0 : val
                }
            }
            guard amount > 0 else { continue }

            var targetDate = ""
            if let m = isoDateRegex?.firstMatch(in: seg, range: nsRange),
               let dRange = Range(m.range(at: 1), in: seg) {
                targetDate = String(seg[dRange])
            } else if let rel = relativeMonthDate(in: seg) {
                // "in 6 months" / "in 2 years" — without a date the reserve never expires
                targetDate = rel
            }

            // Build clean title by stripping the dollar amount and date
            var title = seg
            if let r = dollarRegex?.firstMatch(in: title, range: NSRange(title.startIndex..., in: title)),
               let swiftRange = Range(r.range, in: title) {
                title.removeSubrange(swiftRange)
            }
            if !targetDate.isEmpty {
                title = title.replacingOccurrences(of: targetDate, with: "")
            }
            title = title
                .replacingOccurrences(of: "~", with: "")
                .trimmingCharacters(in: CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: "-:,")))
            if title.isEmpty { title = "Planned expense" }

            results.append(CoachPlanExpense(title: title, targetDate: targetDate, amountDollars: amount))
        }
        return results
    }

    /// "in 6 months" / "in 2 years" -> "yyyy-MM" so planned expenses expire after their month.
    private static func relativeMonthDate(in text: String) -> String? {
        let pattern = #"in\s+(\d{1,2})\s*(months?|years?|yrs?)"#
        guard let regex = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let numRange = Range(match.range(at: 1), in: text),
              let unitRange = Range(match.range(at: 2), in: text),
              let amount = Int(text[numRange]) else { return nil }
        let months = text[unitRange].lowercased().hasPrefix("y") ? amount * 12 : amount
        guard var date = Calendar.current.date(byAdding: .month, value: months, to: Date()) else { return nil }
        date = Calendar.current.date(from: Calendar.current.dateComponents([.year, .month], from: date)) ?? date
        let fmt = DateFormatter()
        fmt.dateFormat = "yyyy-MM"
        fmt.locale = Locale(identifier: "en_US_POSIX")
        return fmt.string(from: date)
    }

    public static func parseRules(from text: String) -> [String] {
        let lower = text.lowercased()
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: ".!,"))
        // Only an actual refusal counts as declining — "no takeout on weekdays" is a rule, not a refusal.
        let refusals = ["no", "none", "n/a", "nope", "nah", "no thanks", "no thank you", "not really",
                        "no rules", "no rule", "nothing", "nothing really", "skip", "skip for now"]
        if lower.isEmpty || refusals.contains(lower) || lower.hasPrefix("skip") {
            return []
        }
        return text
            .components(separatedBy: CharacterSet(charactersIn: "\n;"))
            .map { $0.trimmingCharacters(in: CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: "-•"))) }
            .filter { !$0.isEmpty }
    }
}
