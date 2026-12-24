import CryptoKit
import Foundation

public enum ImporterError: Error, LocalizedError {
    case invalidDate(String)
    case invalidAmount(String)
    case missingColumns([String])
    case unsupportedFormat(String)

    public var errorDescription: String? {
        switch self {
        case .invalidDate(let s): return "Unrecognized date: \(s)"
        case .invalidAmount(let s): return "Unrecognized amount: \(s)"
        case .missingColumns(let h): return "Could not find date/description/amount columns in: \(h.joined(separator: ", "))"
        case .unsupportedFormat(let msg): return msg
        }
    }
}

public enum Importers {
    private static let dateFormats = [
        "yyyy-MM-dd", "MM/dd/yyyy", "M/d/yyyy", "MM/dd/yy", "M/d/yy",
        "yyyy/MM/dd", "dd-MMM-yyyy", "MMM d, yyyy", "MMM dd, yyyy"
    ]

    public static func parseDate(_ text: String) throws -> String {
        var s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if let range = s.range(of: #"^\d{4}-\d{2}-\d{2}T"#, options: .regularExpression) {
            s = String(s[s.startIndex..<s.index(range.upperBound, offsetBy: -1)])
        }
        let inFormatter = DateFormatter()
        inFormatter.locale = Locale(identifier: "en_US_POSIX")
        inFormatter.timeZone = TimeZone(secondsFromGMT: 0)
        // Strict parsing: lenient mode lets "MM/dd/yyyy" swallow a two-digit year
        // ("03/15/26" -> year 26 AD) before the "MM/dd/yy" format is ever tried.
        inFormatter.isLenient = false

        let outFormatter = DateFormatter()
        outFormatter.locale = Locale(identifier: "en_US_POSIX")
        outFormatter.timeZone = TimeZone(secondsFromGMT: 0)
        outFormatter.dateFormat = "yyyy-MM-dd"

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: 0)!

        for fmt in dateFormats {
            inFormatter.dateFormat = fmt
            if let date = inFormatter.date(from: s) {
                // Foundation's DateFormatter matches 2-digit years against "yyyy" as
                // years 0000-0099 even with isLenient = false; skip so "yy" formats handle them.
                if fmt.contains("yyyy") && calendar.component(.year, from: date) < 1000 {
                    continue
                }
                return outFormatter.string(from: date)
            }
        }
        throw ImporterError.invalidDate(text)
    }

    public static func parseCents(_ text: String) throws -> Int64 {
        var t = text.trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "$", with: "")
            .replacingOccurrences(of: ",", with: "")
            .replacingOccurrences(of: " ", with: "")
        if t.isEmpty { return 0 }
        let negative = t.hasPrefix("(") && t.hasSuffix(")")
        if negative {
            t = String(t.dropFirst().dropLast())
        }
        guard let dec = Decimal(string: t) else {
            throw ImporterError.invalidAmount(text)
        }
        var scaled = dec * 100
        var rounded = Decimal()
        NSDecimalRound(&rounded, &scaled, 0, .plain)
        let cents = NSDecimalNumber(decimal: rounded).int64Value
        return negative ? -cents : cents
    }

    private static func norm(_ h: String) -> String {
        h.lowercased().replacingOccurrences(of: #"[^a-z0-9]"#, with: "", options: .regularExpression)
    }

    public static func parseCSVRows(_ text: String) -> [[String]] {
        let cleaned = text.hasPrefix("\u{FEFF}") ? String(text.dropFirst()) : text
        var rows: [[String]] = []
        var currentRow: [String] = []
        var currentField = ""
        var inQuotes = false
        var i = cleaned.startIndex

        while i < cleaned.endIndex {
            let c = cleaned[i]
            if inQuotes {
                if c == "\"" {
                    let next = cleaned.index(after: i)
                    if next < cleaned.endIndex && cleaned[next] == "\"" {
                        currentField.append("\"")
                        i = next
                    } else {
                        inQuotes = false
                    }
                } else {
                    currentField.append(c)
                }
            } else {
                if c == "\"" {
                    inQuotes = true
                } else if c == "," {
                    currentRow.append(currentField)
                    currentField = ""
                } else if c == "\r" {
                    let next = cleaned.index(after: i)
                    if next < cleaned.endIndex && cleaned[next] == "\n" {
                        i = next
                    }
                    currentRow.append(currentField)
                    rows.append(currentRow)
                    currentRow = []
                    currentField = ""
                } else if c == "\n" {
                    currentRow.append(currentField)
                    rows.append(currentRow)
                    currentRow = []
                    currentField = ""
                } else {
                    currentField.append(c)
                }
            }
            i = cleaned.index(after: i)
        }
        if !currentField.isEmpty || !currentRow.isEmpty {
            currentRow.append(currentField)
            rows.append(currentRow)
        }
        return rows
    }

    public static func detectCSVFormat(header: [String]) -> String {
        let h = Set(header.map(norm))
        if Set(["transactiondate", "postdate", "description", "amount"]).isSubset(of: h) { return "chase-credit" }
        if Set(["details", "postingdate", "description", "amount"]).isSubset(of: h) { return "chase-checking" }
        if Set(["date", "description", "debit", "credit"]).isSubset(of: h) ||
           Set(["transactiondate", "debit", "credit"]).isSubset(of: h) { return "debit-credit" }
        if Set(["date", "action", "symbol", "amount"]).isSubset(of: h) { return "schwab-brokerage" }
        if Set(["rundate", "action", "symbol"]).isSubset(of: h) { return "fidelity" }
        if Set(["datetime", "type", "note", "from", "to", "amounttotal"]).isSubset(of: h) { return "venmo" }
        if Set(["date", "description", "cardmember", "amount"]).isSubset(of: h) { return "amex" }
        if Set(["posteddate", "referencenumber", "payee", "amount"]).isSubset(of: h) { return "bofa-credit" }
        if Set(["date", "description", "amount", "runningbal"]).isSubset(of: h) { return "bofa-checking" }
        return "generic"
    }

    private static let positivePurchaseFormats: Set<String> = ["amex"]

    public static func parseCSV(_ text: String, format: String = "auto", invert: Bool = false) throws -> (format: String, rows: [ParsedTx]) {
        let cleaned = text.hasPrefix("\u{FEFF}") ? String(text.dropFirst()) : text
        let rawLines = cleaned.components(separatedBy: .newlines)
        var startIdx = 0
        for (idx, line) in rawLines.prefix(15).enumerated() {
            if line.range(of: "date", options: .caseInsensitive) != nil && line.contains(",") {
                startIdx = idx
                break
            }
        }
        let body = rawLines.dropFirst(startIdx).joined(separator: "\n")
        let allRows = parseCSVRows(body)
        guard let header = allRows.first, !header.isEmpty else {
            return ("generic", [])
        }
        let resolvedFmt = format == "auto" ? detectCSVFormat(header: header) : format
        var colIndex: [String: Int] = [:]
        for (idx, col) in header.enumerated() {
            let key = norm(col)
            if colIndex[key] == nil {
                colIndex[key] = idx
            }
        }

        func find(_ names: [String]) -> Int? {
            for n in names {
                if let idx = colIndex[n] { return idx }
            }
            return nil
        }

        let dateCol = find(["transactiondate", "postingdate", "date", "postdate", "posteddate", "rundate", "datetime"])
        var descCol = find(["description", "payee", "name", "merchant", "memo", "details"])
        let amtCol = find(["amount", "transactionamount", "amountusd", "amounttotal"])
        let debitCol = find(["debit", "withdrawal", "withdrawals", "moneyout"])
        let creditCol = find(["credit", "deposit", "deposits", "moneyin"])
        let catCol = find(["category"])

        if resolvedFmt == "chase-checking" || resolvedFmt == "schwab-brokerage" {
            descCol = colIndex["description"]
        } else if resolvedFmt == "fidelity" {
            descCol = colIndex["action"]
        } else if resolvedFmt == "venmo" {
            descCol = colIndex["note"]
        }

        let shouldInvert = positivePurchaseFormats.contains(resolvedFmt) ? !invert : invert

        guard let dCol = dateCol, let dsCol = descCol, (amtCol != nil || debitCol != nil || creditCol != nil) else {
            throw ImporterError.missingColumns(header)
        }

        func cell(_ row: [String], _ idx: Int?) -> String {
            guard let idx, idx < row.count else { return "" }
            return row[idx]
        }

        var output: [ParsedTx] = []
        for row in allRows.dropFirst() {
            let rawDate = cell(row, dCol).trimmingCharacters(in: .whitespacesAndNewlines)
            if rawDate.isEmpty || rawDate.lowercased().hasPrefix("total") || rawDate.lowercased().hasPrefix("pending") {
                continue
            }
            let datePrefix = rawDate.components(separatedBy: " as of ").first ?? rawDate
            guard let date = try? parseDate(datePrefix) else { continue }

            if resolvedFmt == "venmo" {
                let status = cell(row, colIndex["status"]).trimmingCharacters(in: .whitespacesAndNewlines)
                if !status.isEmpty && status != "Complete" && status != "Issued" {
                    continue
                }
            }

            var cents: Int64
            let rawAmt = cell(row, amtCol).trimmingCharacters(in: .whitespacesAndNewlines)
            let rawDebit = cell(row, debitCol).trimmingCharacters(in: .whitespacesAndNewlines)
            let rawCredit = cell(row, creditCol).trimmingCharacters(in: .whitespacesAndNewlines)

            if amtCol != nil && !rawAmt.isEmpty {
                guard let parsed = try? parseCents(rawAmt) else { continue }
                cents = parsed
            } else if !rawDebit.isEmpty || !rawCredit.isEmpty {
                let debit = (try? parseCents(rawDebit)) ?? 0
                let credit = (try? parseCents(rawCredit)) ?? 0
                cents = abs(credit) - abs(debit)
            } else {
                continue
            }

            if shouldInvert {
                cents = -cents
            }

            let desc: String
            if resolvedFmt == "venmo" {
                desc = venmoDescription(row: row, colIndex: colIndex, cents: cents)
            } else {
                desc = collapseSpaces(cell(row, dsCol))
            }

            let bankCatRaw = cell(row, catCol).trimmingCharacters(in: .whitespacesAndNewlines)
            let bankCat = bankCatRaw.isEmpty ? nil : bankCatRaw

            output.append(ParsedTx(date: date, amountCents: cents, description: desc, bankCategory: bankCat))
        }
        return (resolvedFmt, output)
    }

    private static func venmoDescription(row: [String], colIndex: [String: Int], cents: Int64) -> String {
        func get(_ k: String) -> String {
            guard let idx = colIndex[k], idx < row.count else { return "" }
            return collapseSpaces(row[idx])
        }
        let kind = get("type")
        if kind.lowercased().hasSuffix("transfer") {
            return "Balance transfer (\(kind))"
        }
        let other = cents > 0 ? get("from") : get("to")
        let note = get("note")
        let raw = "\(kind) \(cents > 0 ? "from" : "to") \(other): \(note)"
        return raw.trimmingCharacters(in: CharacterSet(charactersIn: ": "))
    }

    private static func collapseSpaces(_ s: String) -> String {
        s.components(separatedBy: .whitespacesAndNewlines).filter { !$0.isEmpty }.joined(separator: " ")
    }

    // MARK: - OFX / QFX

    public static func parseOFX(_ text: String) -> [ParsedTx] {
        var blocks: [String] = []
        let regex = try? NSRegularExpression(pattern: #"<STMTTRN>(.*?)</STMTTRN>"#, options: [.dotMatchesLineSeparators, .caseInsensitive])
        let nsText = text as NSString
        if let matches = regex?.matches(in: text, range: NSRange(location: 0, length: nsText.length)), !matches.isEmpty {
            blocks = matches.map { nsText.substring(with: $0.range(at: 1)) }
        } else {
            // SGML without closing tags
            let parts = text.components(separatedBy: "<STMTTRN>").dropFirst()
            for part in parts {
                let end = part.components(separatedBy: "</BANKTRANLIST>").first ?? part
                blocks.append(end.components(separatedBy: "</CCSTMTRS>").first ?? end)
            }
        }

        func field(_ block: String, _ tag: String) -> String? {
            guard let rx = try? NSRegularExpression(pattern: "<\(tag)>([^<\\r\\n]*)", options: [.caseInsensitive]) else {
                return nil
            }
            let ns = block as NSString
            guard let m = rx.firstMatch(in: block, range: NSRange(location: 0, length: ns.length)) else { return nil }
            return ns.substring(with: m.range(at: 1)).trimmingCharacters(in: .whitespacesAndNewlines)
        }

        var out: [ParsedTx] = []
        for b in blocks {
            guard let posted = field(b, "DTPOSTED"), posted.count >= 8,
                  let amount = field(b, "TRNAMT"),
                  let cents = try? parseCents(amount) else { continue }
            let y = posted.prefix(4)
            let m = posted.dropFirst(4).prefix(2)
            let d = posted.dropFirst(6).prefix(2)
            let date = "\(y)-\(m)-\(d)"
            let name = field(b, "NAME") ?? ""
            let memo = field(b, "MEMO") ?? ""
            let desc = (memo.isEmpty || name.contains(memo)) ? name : "\(name) \(memo)"
            out.append(ParsedTx(
                date: date,
                amountCents: cents,
                description: collapseSpaces(desc),
                fitid: field(b, "FITID")
            ))
        }
        return out
    }

    public static func parseStatement(text: String, filename: String, invert: Bool = false) throws -> (format: String, rows: [ParsedTx]) {
        let lower = filename.lowercased()
        let isOFX = lower.hasSuffix(".ofx") || lower.hasSuffix(".qfx") || text.prefix(2000).uppercased().contains("<OFX>")
        if isOFX {
            let rows = parseOFX(text)
            guard invert else { return ("ofx", rows) }
            return ("ofx", rows.map {
                ParsedTx(date: $0.date, amountCents: -$0.amountCents, description: $0.description,
                         bankCategory: $0.bankCategory, fitid: $0.fitid)
            })
        }
        return try parseCSV(text, format: "auto", invert: invert)
    }

    // MARK: - Broker Positions CSV

    public static func parsePositionsCSV(_ text: String, defaultAccountName: String = "Brokerage") throws -> [Holding] {
        let cleaned = text.hasPrefix("\u{FEFF}") ? String(text.dropFirst()) : text
        let rawLines = cleaned.components(separatedBy: .newlines)
        guard let startIdx = rawLines.prefix(20).firstIndex(where: {
            $0.lowercased().contains("symbol") &&
            $0.range(of: #"(current|market)\s*value"#, options: [.regularExpression, .caseInsensitive]) != nil
        }) else {
            throw ImporterError.unsupportedFormat("No Symbol + Current/Market Value header found.")
        }

        let body = rawLines.dropFirst(startIdx).joined(separator: "\n")
        let rows = parseCSVRows(body)
        guard let header = rows.first else { return [] }

        var colIndex: [String: Int] = [:]
        for (idx, col) in header.enumerated() {
            let k = norm(col)
            if colIndex[k] == nil { colIndex[k] = idx }
        }
        guard let symCol = colIndex["symbol"],
              let valCol = colIndex["currentvalue"] ?? colIndex["marketvalue"] else {
            throw ImporterError.missingColumns(header)
        }
        let acctCol = colIndex["accountname"] ?? colIndex["accountnumber"]
        let descCol = colIndex["description"]
        let qtyCol = colIndex["quantity"] ?? colIndex["qty"] ?? colIndex["shares"]
        let priceCol = colIndex["lastprice"] ?? colIndex["price"]
        let costCol = colIndex["costbasistotal"] ?? colIndex["costbasis"] ?? colIndex["totalcostbasis"]

        let skipSymbols: Set<String> = ["account total", "pending activity", "total", ""]

        func cell(_ row: [String], _ idx: Int?) -> String {
            guard let idx, idx < row.count else { return "" }
            return row[idx].trimmingCharacters(in: .whitespacesAndNewlines)
        }

        var holdings: [Holding] = []
        for row in rows.dropFirst() {
            var sym = cell(row, symCol)
            while sym.hasSuffix("*") { sym.removeLast() }
            if skipSymbols.contains(sym.lowercased()) { continue }
            let rawVal = cell(row, valCol)
            if rawVal.isEmpty || rawVal == "--" || rawVal.uppercased() == "N/A" { continue }
            guard let valueCents = try? parseCents(rawVal) else { continue }
            if sym.lowercased().hasPrefix("cash") { sym = "CASH" }

            let account = acctCol != nil ? cell(row, acctCol) : defaultAccountName
            let desc = cell(row, descCol)
            let qtyStr = cell(row, qtyCol).replacingOccurrences(of: ",", with: "").replacingOccurrences(of: "$", with: "")
            let qty = Double(qtyStr)
            let rawPrice = cell(row, priceCol)
            let priceCents = (rawPrice.isEmpty || rawPrice == "--") ? nil : (try? parseCents(rawPrice))
            let rawCost = cell(row, costCol)
            let costCents = (sym == "CASH" || rawCost.isEmpty || rawCost == "--") ? nil : (try? parseCents(rawCost))

            holdings.append(Holding(
                account: account.isEmpty ? defaultAccountName : account,
                symbol: sym.uppercased(),
                description: desc,
                valueCents: valueCents,
                quantity: qty,
                priceCents: priceCents,
                costBasisCents: costCents
            ))
        }
        return holdings
    }

    // MARK: - Dedupe Keys

    public static func dedupeKeys(account: String, rows: [ParsedTx]) -> [String] {
        var seen: [String: Int] = [:]
        return rows.map { r in
            let base: String
            if let fitid = r.fitid, !fitid.isEmpty {
                base = "\(account)|fitid|\(fitid)"
            } else {
                base = "\(account)|\(r.date)|\(r.amountCents)|\(r.description.lowercased())"
            }
            let n = seen[base, default: 0]
            seen[base] = n + 1
            let digest = SHA256.hash(data: Data("\(base)|\(n)".utf8))
            return digest.map { String(format: "%02x", $0) }.joined().prefix(32).description
        }
    }
}
