import Foundation
import SQLite3

public enum DatabaseError: Error, LocalizedError {
    case openFailed(String)
    case executeFailed(String)
    case prepareFailed(String)
    case stepFailed(String)
    case unknownAccount(String)

    public var errorDescription: String? {
        switch self {
        case .openFailed(let msg): return "Could not open database: \(msg)"
        case .executeFailed(let msg): return "SQL error: \(msg)"
        case .prepareFailed(let msg): return "SQL prepare error: \(msg)"
        case .stepFailed(let msg): return "SQL step error: \(msg)"
        case .unknownAccount(let name): return "Unknown account: \(name)"
        }
    }
}

private let SQLITE_TRANSIENT = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

/// SQLite ledger matching `fintrack/db.py` schema so `finance.db` is interchangeable with desktop fintrack.
public final class FintrackDatabase {
    private var db: OpaquePointer?
    public let path: String

    public static let schemaSQL = """
    CREATE TABLE IF NOT EXISTS accounts (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE,
        institution TEXT,
        kind        TEXT NOT NULL DEFAULT 'checking',
        currency    TEXT NOT NULL DEFAULT 'USD',
        created_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS imports (
        id           INTEGER PRIMARY KEY,
        account_id   INTEGER NOT NULL REFERENCES accounts(id),
        source_file  TEXT NOT NULL,
        format       TEXT NOT NULL,
        rows_added   INTEGER NOT NULL,
        rows_skipped INTEGER NOT NULL,
        imported_at  TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS transactions (
        id              INTEGER PRIMARY KEY,
        account_id      INTEGER NOT NULL REFERENCES accounts(id),
        date            TEXT NOT NULL,
        amount_cents    INTEGER NOT NULL,
        description     TEXT NOT NULL,
        merchant        TEXT NOT NULL,
        category        TEXT,
        category_source TEXT,
        bank_category   TEXT,
        import_id       INTEGER REFERENCES imports(id),
        dedupe_key      TEXT NOT NULL UNIQUE
    );
    CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
    CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category);

    CREATE TABLE IF NOT EXISTS balances (
        account_id    INTEGER NOT NULL REFERENCES accounts(id),
        date          TEXT NOT NULL,
        balance_cents INTEGER NOT NULL,
        PRIMARY KEY (account_id, date)
    );

    CREATE TABLE IF NOT EXISTS snapshots (
        date              TEXT PRIMARY KEY,
        cash_cents        INTEGER NOT NULL,
        investments_cents INTEGER NOT NULL,
        debt_cents        INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS category_rules (
        id       INTEGER PRIMARY KEY,
        pattern  TEXT NOT NULL,
        category TEXT NOT NULL,
        priority INTEGER NOT NULL DEFAULT 100,
        UNIQUE(pattern, category)
    );

    CREATE TABLE IF NOT EXISTS custom_categories (
        name TEXT PRIMARY KEY
    );

    CREATE TABLE IF NOT EXISTS merchant_categories (
        merchant TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        source   TEXT NOT NULL DEFAULT 'manual'
    );

    CREATE TABLE IF NOT EXISTS holdings (
        account          TEXT NOT NULL,
        symbol           TEXT NOT NULL,
        description      TEXT NOT NULL DEFAULT '',
        value_cents      INTEGER NOT NULL,
        quantity         REAL,
        price_cents      INTEGER,
        cost_basis_cents INTEGER,
        updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (account, symbol)
    );
    """

    public init(path: String = ":memory:") throws {
        self.path = path
        if path != ":memory:" {
            let url = URL(fileURLWithPath: path)
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        }
        var handle: OpaquePointer?
        if sqlite3_open(path, &handle) != SQLITE_OK {
            let msg = handle.map { String(cString: sqlite3_errmsg($0)) } ?? "unknown"
            sqlite3_close(handle)
            throw DatabaseError.openFailed(msg)
        }
        self.db = handle
        try execute("PRAGMA foreign_keys = ON;")
        try execute(Self.schemaSQL)
    }

    deinit {
        if let db {
            sqlite3_close(db)
        }
    }

    /// Number of rows modified by the most recently executed INSERT/UPDATE/DELETE statement.
    public var changes: Int32 {
        sqlite3_changes(db)
    }

    public func execute(_ sql: String) throws {
        var errMsg: UnsafeMutablePointer<CChar>?
        if sqlite3_exec(db, sql, nil, nil, &errMsg) != SQLITE_OK {
            let msg = errMsg.map { String(cString: $0) } ?? lastErrorMessage()
            sqlite3_free(errMsg)
            throw DatabaseError.executeFailed(msg)
        }
    }

    private func lastErrorMessage() -> String {
        guard let db else { return "database closed" }
        return String(cString: sqlite3_errmsg(db))
    }

    private func prepare(_ sql: String) throws -> OpaquePointer {
        var stmt: OpaquePointer?
        if sqlite3_prepare_v2(db, sql, -1, &stmt, nil) != SQLITE_OK {
            throw DatabaseError.prepareFailed(lastErrorMessage())
        }
        return stmt!
    }

    private func bind(_ stmt: OpaquePointer, index: Int32, value: Any?) {
        guard let value else {
            sqlite3_bind_null(stmt, index)
            return
        }
        switch value {
        case let v as Int64:
            sqlite3_bind_int64(stmt, index, v)
        case let v as Int:
            sqlite3_bind_int64(stmt, index, Int64(v))
        case let v as Double:
            sqlite3_bind_double(stmt, index, v)
        case let v as String:
            sqlite3_bind_text(stmt, index, v, -1, SQLITE_TRANSIENT)
        default:
            sqlite3_bind_text(stmt, index, String(describing: value), -1, SQLITE_TRANSIENT)
        }
    }

    @discardableResult
    public func run(_ sql: String, params: [Any?] = []) throws -> Int64 {
        let stmt = try prepare(sql)
        defer { sqlite3_finalize(stmt) }
        for (i, p) in params.enumerated() {
            bind(stmt, index: Int32(i + 1), value: p)
        }
        let rc = sqlite3_step(stmt)
        if rc != SQLITE_DONE && rc != SQLITE_ROW {
            throw DatabaseError.stepFailed(lastErrorMessage())
        }
        return sqlite3_last_insert_rowid(db)
    }

    public func query<T>(_ sql: String, params: [Any?] = [], map: (OpaquePointer) -> T) throws -> [T] {
        let stmt = try prepare(sql)
        defer { sqlite3_finalize(stmt) }
        for (i, p) in params.enumerated() {
            bind(stmt, index: Int32(i + 1), value: p)
        }
        var results: [T] = []
        while true {
            let rc = sqlite3_step(stmt)
            if rc == SQLITE_ROW {
                results.append(map(stmt))
            } else if rc == SQLITE_DONE {
                break
            } else {
                throw DatabaseError.stepFailed(lastErrorMessage())
            }
        }
        return results
    }

    public func inTransaction<T>(_ block: () throws -> T) throws -> T {
        try execute("BEGIN IMMEDIATE;")
        do {
            let value = try block()
            try execute("COMMIT;")
            return value
        } catch {
            try? execute("ROLLBACK;")
            throw error
        }
    }

    // MARK: - Column helpers

    public static func colString(_ stmt: OpaquePointer, _ idx: Int32) -> String? {
        guard sqlite3_column_type(stmt, idx) != SQLITE_NULL,
              let cstr = sqlite3_column_text(stmt, idx) else { return nil }
        return String(cString: cstr)
    }

    public static func colInt64(_ stmt: OpaquePointer, _ idx: Int32) -> Int64? {
        guard sqlite3_column_type(stmt, idx) != SQLITE_NULL else { return nil }
        return sqlite3_column_int64(stmt, idx)
    }

    public static func colDouble(_ stmt: OpaquePointer, _ idx: Int32) -> Double? {
        guard sqlite3_column_type(stmt, idx) != SQLITE_NULL else { return nil }
        return sqlite3_column_double(stmt, idx)
    }

    // MARK: - Accounts

    @discardableResult
    public func getOrCreateAccount(name: String, kind: AccountKind = .checking, institution: String? = nil) throws -> Int64 {
        let existing = try query("SELECT id FROM accounts WHERE name = ?", params: [name]) { stmt in
            Self.colInt64(stmt, 0)!
        }
        if let first = existing.first {
            return first
        }
        return try run("INSERT INTO accounts(name, kind, institution) VALUES (?, ?, ?)",
                       params: [name, kind.rawValue, institution])
    }

    public func listAccounts() throws -> [Account] {
        try query("SELECT id, name, institution, kind, currency FROM accounts ORDER BY name") { stmt in
            Account(
                id: Self.colInt64(stmt, 0) ?? 0,
                name: Self.colString(stmt, 1) ?? "",
                institution: Self.colString(stmt, 2),
                kind: AccountKind(rawValue: Self.colString(stmt, 3) ?? "checking") ?? .checking,
                currency: Self.colString(stmt, 4) ?? "USD"
            )
        }
    }

    // MARK: - Transactions & Imports

    @discardableResult
    public func importRows(
        _ rows: [ParsedTx],
        accountName: String,
        kind: AccountKind,
        sourceFile: String,
        format: String
    ) throws -> ImportResult {
        try Categorizer.seedDefaultRules(self)
        let rules = try Categorizer.loadRules(self)
        let keys = Importers.dedupeKeys(account: accountName, rows: rows)

        return try inTransaction {
            let accountId = try getOrCreateAccount(name: accountName, kind: kind)
            let importId = try run(
                "INSERT INTO imports(account_id, source_file, format, rows_added, rows_skipped) VALUES (?, ?, ?, 0, 0)",
                params: [accountId, sourceFile, format]
            )
            var added = 0
            var skipped = 0
            for (row, key) in zip(rows, keys) {
                let merchant = Categorizer.normalizeMerchant(row.description)
                let (cat, src) = Categorizer.categorize(
                    description: row.description,
                    bankCategory: row.bankCategory,
                    rules: rules,
                    amountCents: row.amountCents
                )
                let before = sqlite3_changes(db)
                _ = before
                let stmt = try prepare("""
                    INSERT OR IGNORE INTO transactions
                        (account_id, date, amount_cents, description, merchant, category, category_source, bank_category, import_id, dedupe_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """)
                defer { sqlite3_finalize(stmt) }
                bind(stmt, index: 1, value: accountId)
                bind(stmt, index: 2, value: row.date)
                bind(stmt, index: 3, value: row.amountCents)
                bind(stmt, index: 4, value: row.description)
                bind(stmt, index: 5, value: merchant)
                bind(stmt, index: 6, value: cat)
                bind(stmt, index: 7, value: src)
                bind(stmt, index: 8, value: row.bankCategory)
                bind(stmt, index: 9, value: importId)
                bind(stmt, index: 10, value: key)
                let rc = sqlite3_step(stmt)
                if rc != SQLITE_DONE {
                    throw DatabaseError.stepFailed(lastErrorMessage())
                }
                if sqlite3_changes(db) > 0 {
                    added += 1
                } else {
                    skipped += 1
                }
            }
            try run("UPDATE imports SET rows_added = ?, rows_skipped = ? WHERE id = ?",
                    params: [added, skipped, importId])
            _ = try Categorizer.linkTransfers(self)
            return ImportResult(account: accountName, format: format, added: added, skipped: skipped)
        }
    }

    public func fetchTransactions(month: String? = nil, category: String? = nil, limit: Int = 500) throws -> [Transaction] {
        // Mirror the analysis exclusions so drill-down rows match the category totals:
        // no Transfers and no brokerage/retirement accounts.
        var sql = """
            SELECT t.id, t.account_id, a.name, a.kind, t.date, t.amount_cents,
                   t.description, t.merchant, t.category, t.category_source, t.bank_category
            FROM transactions t
            JOIN accounts a ON a.id = t.account_id
            WHERE COALESCE(t.category, '') != 'Transfer'
              AND a.kind NOT IN ('brokerage', 'retirement')
        """
        var params: [Any?] = []
        if let month {
            let (start, end) = AnalysisEngine.monthBounds(month)
            sql += " AND t.date >= ? AND t.date < ?"
            params.append(start)
            params.append(end)
        }
        if let category {
            if category == "Uncategorized" {
                sql += " AND t.category IS NULL"
            } else {
                sql += " AND t.category = ?"
                params.append(category)
            }
        }
        sql += " ORDER BY t.date DESC, t.id DESC LIMIT ?"
        params.append(limit)
        return try query(sql, params: params) { stmt in
            Transaction(
                id: Self.colInt64(stmt, 0) ?? 0,
                accountId: Self.colInt64(stmt, 1) ?? 0,
                accountName: Self.colString(stmt, 2) ?? "",
                accountKind: AccountKind(rawValue: Self.colString(stmt, 3) ?? "checking") ?? .checking,
                date: Self.colString(stmt, 4) ?? "",
                amountCents: Self.colInt64(stmt, 5) ?? 0,
                description: Self.colString(stmt, 6) ?? "",
                merchant: Self.colString(stmt, 7) ?? "",
                category: Self.colString(stmt, 8),
                categorySource: Self.colString(stmt, 9),
                bankCategory: Self.colString(stmt, 10)
            )
        }
    }

    // MARK: - Balances & Snapshots

    @discardableResult
    public func setBalance(accountName: String, amountDollars: Double, date: String? = nil) throws -> String {
        let rows = try query("SELECT id, kind FROM accounts WHERE name = ?", params: [accountName]) { stmt in
            (Self.colInt64(stmt, 0)!, AccountKind(rawValue: Self.colString(stmt, 1) ?? "checking") ?? .checking)
        }
        guard let (accountId, kind) = rows.first else {
            throw DatabaseError.unknownAccount(accountName)
        }
        var cents = Int64((amountDollars * 100.0).rounded())
        if kind == .credit && cents > 0 {
            cents = -cents
        }
        let day = date ?? Self.todayISO()
        try run("INSERT OR REPLACE INTO balances(account_id, date, balance_cents) VALUES (?, ?, ?)",
                params: [accountId, day, cents])
        return day
    }

    public func latestBalances() throws -> [(accountId: Int64, name: String, kind: AccountKind, balanceCents: Int64, date: String)] {
        try query("""
            SELECT a.id, a.name, a.kind, b.balance_cents, b.date
            FROM accounts a JOIN balances b ON b.account_id = a.id
            WHERE b.date = (SELECT MAX(date) FROM balances WHERE account_id = a.id)
            ORDER BY a.kind, a.name
        """) { stmt in
            (
                Self.colInt64(stmt, 0) ?? 0,
                Self.colString(stmt, 1) ?? "",
                AccountKind(rawValue: Self.colString(stmt, 2) ?? "checking") ?? .checking,
                Self.colInt64(stmt, 3) ?? 0,
                Self.colString(stmt, 4) ?? ""
            )
        }
    }

    public func recordSnapshot(_ summary: NetWorthSummary, date: String? = nil) throws {
        guard !summary.accounts.isEmpty || summary.investmentsCents != 0 else { return }
        try run(
            "INSERT OR REPLACE INTO snapshots(date, cash_cents, investments_cents, debt_cents) VALUES (?, ?, ?, ?)",
            params: [date ?? Self.todayISO(), summary.cashCents, summary.investmentsCents, summary.debtCents]
        )
    }

    public func netWorthHistory() throws -> [NetWorthSnapshot] {
        try query("SELECT date, cash_cents, investments_cents, debt_cents FROM snapshots ORDER BY date") { stmt in
            NetWorthSnapshot(
                date: Self.colString(stmt, 0) ?? "",
                cashCents: Self.colInt64(stmt, 1) ?? 0,
                investmentsCents: Self.colInt64(stmt, 2) ?? 0,
                debtCents: Self.colInt64(stmt, 3) ?? 0
            )
        }
    }

    // MARK: - Holdings

    public func replaceHoldings(_ holdings: [Holding], forAccount account: String? = nil) throws {
        try inTransaction {
            if let account {
                try run("DELETE FROM holdings WHERE account = ?", params: [account])
            } else {
                try run("DELETE FROM holdings")
            }
            for h in holdings {
                try run("""
                    INSERT OR REPLACE INTO holdings
                        (account, symbol, description, value_cents, quantity, price_cents, cost_basis_cents)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, params: [h.account, h.symbol, h.description, h.valueCents, h.quantity, h.priceCents, h.costBasisCents])
            }
        }
    }

    public func fetchHoldings() throws -> [Holding] {
        try query("""
            SELECT account, symbol, description, value_cents, quantity, price_cents, cost_basis_cents
            FROM holdings
            ORDER BY value_cents DESC
        """) { stmt in
            Holding(
                account: Self.colString(stmt, 0) ?? "",
                symbol: Self.colString(stmt, 1) ?? "",
                description: Self.colString(stmt, 2) ?? "",
                valueCents: Self.colInt64(stmt, 3) ?? 0,
                quantity: Self.colDouble(stmt, 4),
                priceCents: Self.colInt64(stmt, 5),
                costBasisCents: Self.colInt64(stmt, 6)
            )
        }
    }

    public func updateHoldingPrices(_ pricesBySymbol: [String: Int64]) throws {
        let current = try fetchHoldings()
        try inTransaction {
            for h in current {
                guard let newPrice = pricesBySymbol[h.symbol.uppercased()],
                      let qty = h.quantity, qty > 0 else { continue }
                let newValue = Int64((qty * Double(newPrice)).rounded())
                try run(
                    "UPDATE holdings SET price_cents = ?, value_cents = ?, updated_at = datetime('now') WHERE account = ? AND symbol = ?",
                    params: [newPrice, newValue, h.account, h.symbol]
                )
            }
        }
    }

    public func listCustomCategories() throws -> [String] {
        try query("SELECT name FROM custom_categories ORDER BY name") { stmt in
            String(cString: sqlite3_column_text(stmt, 0))
        }
    }

    public func addCustomCategory(_ name: String) throws {
        _ = try run("INSERT OR IGNORE INTO custom_categories (name) VALUES (?)", params: [name])
    }

    public static func todayISO() -> String {
        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd"
        df.locale = Locale(identifier: "en_US_POSIX")
        return df.string(from: Date())
    }
}
