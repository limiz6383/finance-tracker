import SwiftUI
import UniformTypeIdentifiers

struct SettingsView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var showImportSheet = false
    @State private var showPositionsImporter = false
    @State private var showBalanceSheet = false
    @State private var showNotesEditor = false
    @State private var showGoalsEditor = false
    @State private var showCoachOnboarding = false
    @State private var apiKeyInput = ""

    var body: some View {
        @Bindable var bindableStore = store
        NavigationStack {
            Form {
                Section("Data Mode") {
                    Toggle("Use Demo Data", isOn: $bindableStore.useDemoData)
                    if store.useDemoData {
                        Button("Reset Demo Data") {
                            store.resetDemoData()
                        }
                    }
                }

                Section("Import & Accounts") {
                    Button {
                        showImportSheet = true
                    } label: {
                        Label("Import Bank Statement (CSV / OFX / QFX)", systemImage: "doc.badge.plus")
                    }

                    Button {
                        showPositionsImporter = true
                    } label: {
                        Label("Import Broker Positions CSV", systemImage: "chart.pie")
                    }

                    Button {
                        showBalanceSheet = true
                    } label: {
                        Label("Update Account Balances", systemImage: "dollarsign.circle")
                    }
                }

                Section("Goals & Financial Context") {
                    Button {
                        showCoachOnboarding = true
                    } label: {
                        Label("Financial Coach Onboarding", systemImage: "sparkles")
                    }

                    Button {
                        showGoalsEditor = true
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Label("Goals, Targets & Guardrails", systemImage: "target")
                            if !store.portfolioConfig.primaryGoal.isEmpty {
                                Text(store.portfolioConfig.primaryGoal)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                        }
                    }

                    Button {
                        showNotesEditor = true
                    } label: {
                        Label("Edit Personal Notes (me.md)", systemImage: "note.text")
                    }
                }

                Section {
                    if store.simpleFINConnected {
                        HStack {
                            Label("SimpleFIN Connected", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(.green)
                            Spacer()
                            Button("Disconnect", role: .destructive) {
                                store.disconnectSimpleFIN()
                            }
                            .controlSize(.small)
                        }
                        if let lastSync = store.lastSimpleFINSyncDate {
                            Text("Last synced \(lastSync.formatted(date: .abbreviated, time: .shortened))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Button {
                            Task { await store.syncSimpleFIN() }
                        } label: {
                            HStack {
                                Label("Sync Now", systemImage: "arrow.clockwise")
                                if store.isSyncing { ProgressView().controlSize(.mini) }
                            }
                        }
                        .disabled(store.isSyncing)
                    } else {
                        SimpleFINConnectView()
                            .environment(store)
                    }
                } header: {
                    Text("Bank Sync — SimpleFIN")
                } footer: {
                    Text("Connect your banks on [SimpleFIN Bridge](https://beta-bridge.simplefin.org), paste the setup token here. Read-only. Transactions, balances, and holdings sync automatically once a day when connected.")
                }

                Section {
                    if store.snapTradeConnected {
                        HStack {
                            Label("SnapTrade Connected", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(.green)
                            Spacer()
                            Button("Disconnect", role: .destructive) {
                                store.disconnectSnapTrade()
                            }
                            .controlSize(.small)
                        }
                        if let lastSync = store.lastSnapTradeSyncDate {
                            Text("Last synced \(lastSync.formatted(date: .abbreviated, time: .shortened))")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        Button {
                            Task { await store.syncSnapTrade() }
                        } label: {
                            HStack {
                                Label("Sync Now", systemImage: "arrow.clockwise")
                                if store.isSyncing { ProgressView().controlSize(.mini) }
                            }
                        }
                        .disabled(store.isSyncing)
                    } else {
                        SnapTradeConnectView()
                            .environment(store)
                    }
                } header: {
                    Text("Broker Holdings — SnapTrade")
                } footer: {
                    Text("Connect Fidelity (or other brokers) in your [SnapTrade Personal dashboard](https://snaptrade.com), then enter your Personal client ID and consumer key. Read-only, never trades. Holdings sync automatically once a day.")
                }

                Section {
                    SecureField(
                        store.hasAPIKey ? "Saved in Keychain (enter new to replace)" : "sk-ant-...",
                        text: $apiKeyInput
                    )
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()

                    HStack {
                        Button("Save Key") {
                            store.saveAPIKey(apiKeyInput)
                            apiKeyInput = ""
                        }
                        .disabled(apiKeyInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)

                        if store.hasAPIKey {
                            Spacer()
                            Button("Remove Key", role: .destructive) {
                                store.saveAPIKey("")
                            }
                        }
                    }
                } header: {
                    Text("Anthropic API Key (Optional)")
                } footer: {
                    Text("Stored only in your iPhone's Keychain. Used for the Ask chat tab.")
                }

                Section("Privacy & Backup") {
                    Toggle("Lock with Face ID / Passcode", isOn: $bindableStore.requireFaceID)
                    ShareLink(item: store.activeDatabaseURL) {
                        Label("Export SQLite Database (finance.db)", systemImage: "square.and.arrow.up")
                    }
                }
            }
            .navigationTitle("Settings")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
            .sheet(isPresented: $showImportSheet) {
                StatementImportSheet().environment(store)
            }
            .sheet(isPresented: $showBalanceSheet) {
                BalanceEditorSheet().environment(store)
            }
            .sheet(isPresented: $showNotesEditor) {
                NotesEditorSheet().environment(store)
            }
            .sheet(isPresented: $showGoalsEditor) {
                GoalsSettingsView().environment(store)
            }
            .sheet(isPresented: $showCoachOnboarding) {
                CoachOnboardingView().environment(store)
            }
            .fileImporter(
                isPresented: $showPositionsImporter,
                allowedContentTypes: [.commaSeparatedText, .plainText]
            ) { result in
                if case .success(let url) = result {
                    store.importPositionsCSV(url: url)
                }
            }
        }
    }
}

struct StatementImportSheet: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var accountName = ""
    @State private var accountKind: AccountKind = .checking
    @State private var invertSigns = false
    @State private var showFilePicker = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Account") {
                    TextField("Account name (e.g. chase-sapphire)", text: $accountName)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Picker("Type", selection: $accountKind) {
                        ForEach(AccountKind.allCases) { kind in
                            Text(kind.displayName).tag(kind)
                        }
                    }
                    Toggle("Flip signs (purchases listed as positive)", isOn: $invertSigns)
                }

                Section {
                    Button {
                        showFilePicker = true
                    } label: {
                        Label("Choose CSV / OFX / QFX File", systemImage: "folder")
                            .frame(maxWidth: .infinity)
                    }
                    .disabled(accountName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                } footer: {
                    Text("Supports Chase, Bank of America, Amex, Venmo, Fidelity, Schwab, generic CSVs, and OFX/QFX files. Re-importing overlapping statements safely skips duplicates.")
                }
            }
            .navigationTitle("Import Statement")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Cancel") { dismiss() }
                }
            }
            .fileImporter(
                isPresented: $showFilePicker,
                allowedContentTypes: [.commaSeparatedText, .plainText, .xml, .data]
            ) { result in
                if case .success(let url) = result {
                    store.importStatement(url: url, accountName: accountName, kind: accountKind, invert: invertSigns)
                    dismiss()
                }
            }
        }
    }
}

struct BalanceEditorSheet: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var accountName = ""
    @State private var accountKind: AccountKind = .checking
    @State private var amountText = ""

    var body: some View {
        NavigationStack {
            Form {
                if !store.netWorth.accounts.isEmpty {
                    Section("Current Balances") {
                        ForEach(store.netWorth.accounts) { acct in
                            Button {
                                accountName = acct.account
                                accountKind = acct.kind
                                let val = acct.kind == .credit ? abs(acct.balanceCents) : acct.balanceCents
                                amountText = String(format: "%.2f", Double(val) / 100.0)
                            } label: {
                                HStack {
                                    VStack(alignment: .leading) {
                                        Text(acct.account).foregroundStyle(.primary)
                                        Text("\(acct.kind.displayName) • \(acct.asOf)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    Text(MoneyFormatter.format(acct.balanceCents))
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(acct.balanceCents < 0 ? .red : .primary)
                                }
                            }
                        }
                    }
                }

                Section {
                    TextField("Account name", text: $accountName)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Picker("Type", selection: $accountKind) {
                        ForEach(AccountKind.allCases) { kind in
                            Text(kind.displayName).tag(kind)
                        }
                    }
                    TextField(accountKind == .credit ? "Amount owed (e.g. 1150.64)" : "Balance (e.g. 5600.00)", text: $amountText)
                        .keyboardType(.decimalPad)
                    Button("Save Balance") {
                        if let dollars = Double(amountText.replacingOccurrences(of: ",", with: "")) {
                            store.updateBalance(accountName: accountName, kind: accountKind, amountDollars: dollars)
                            dismiss()
                        }
                    }
                    .disabled(accountName.trimmingCharacters(in: .whitespaces).isEmpty || Double(amountText) == nil)
                } header: {
                    Text("Add or Update Balance")
                } footer: {
                    Text("For credit cards, enter what you owe as a positive number.")
                }
            }
            .navigationTitle("Account Balances")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }
}

struct NotesEditorSheet: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""

    var body: some View {
        NavigationStack {
            TextEditor(text: $text)
                .font(.body)
                .padding()
                .navigationTitle("Goals & Rules (me.md)")
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("Cancel") { dismiss() }
                    }
                    ToolbarItemGroup(placement: .topBarTrailing) {
                        Button("Template") {
                            if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                                text = MeTemplate.starterMarkdown
                            } else {
                                text += "\n\n" + MeTemplate.starterMarkdown
                            }
                        }
                        Button("Save") {
                            store.saveNotes(text)
                            dismiss()
                        }
                        .fontWeight(.semibold)
                    }
                }
                .onAppear {
                    text = store.userNotes
                }
        }
    }
}

// MARK: - SimpleFIN Connect Form

private struct SimpleFINConnectView: View {
    @Environment(AppStore.self) private var store
    @State private var tokenInput = ""
    @State private var isConnecting = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Paste your setup token from SimpleFIN Bridge")
                .font(.subheadline.weight(.medium))
            SecureField("Setup token (base64)", text: $tokenInput)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button {
                guard !tokenInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
                isConnecting = true
                Task {
                    await store.connectSimpleFIN(setupToken: tokenInput)
                    isConnecting = false
                    tokenInput = ""
                }
            } label: {
                HStack {
                    if isConnecting {
                        ProgressView()
                            .controlSize(.mini)
                    }
                    Text(isConnecting ? "Connecting..." : "Connect SimpleFIN")
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(tokenInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isConnecting)
        }
    }
}

// MARK: - SnapTrade Connect Form

private struct SnapTradeConnectView: View {
    @Environment(AppStore.self) private var store
    @State private var clientIdInput = ""
    @State private var consumerKeyInput = ""
    @State private var isConnecting = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Enter your SnapTrade Personal keys")
                .font(.subheadline.weight(.medium))
            TextField("Client ID", text: $clientIdInput)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            SecureField("Consumer Key", text: $consumerKeyInput)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button {
                guard !clientIdInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                      !consumerKeyInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
                isConnecting = true
                Task {
                    await store.connectSnapTrade(clientId: clientIdInput, consumerKey: consumerKeyInput)
                    isConnecting = false
                    clientIdInput = ""
                    consumerKeyInput = ""
                }
            } label: {
                HStack {
                    if isConnecting {
                        ProgressView()
                            .controlSize(.mini)
                    }
                    Text(isConnecting ? "Validating..." : "Connect SnapTrade")
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .disabled(
                clientIdInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                consumerKeyInput.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                isConnecting
            )
        }
    }
}
