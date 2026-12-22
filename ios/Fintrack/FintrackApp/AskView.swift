import SwiftUI

struct AskView: View {
    @Environment(AppStore.self) private var store
    @Binding var showSettings: Bool
    @State private var showCoachSheet = false
    @State private var draft = ""

    private let suggestions = [
        "Should I buy a $400 jacket?",
        "How is my savings rate looking?",
        "What should I rebalance first?",
        "Summarize my recurring subscriptions"
    ]

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if !store.hasAPIKey {
                    VStack(spacing: 10) {
                        Image(systemName: "key.fill")
                            .font(.title2)
                            .foregroundStyle(.orange)
                        Text("Optional AI Chat")
                            .font(.headline)
                        Text("Add your Anthropic API key in Settings (stored securely in iOS Keychain) to ask questions about your spending, goals, and portfolio. Everything else in fintrack works 100% offline.")
                            .font(.caption)
                            .multilineTextAlignment(.center)
                            .foregroundStyle(.secondary)
                        Button("Open Settings") {
                            showSettings = true
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.small)
                    }
                    .padding()
                    .frame(maxWidth: .infinity)
                    .background(Color(.secondarySystemGroupedBackground))
                }

                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 12) {
                            if store.chatMessages.isEmpty {
                                VStack(alignment: .leading, spacing: 10) {
                                    Text("Ask about your numbers")
                                        .font(.headline)
                                    Text("Questions use your on-device net worth, cash flow, holdings, and goals from me.md.")
                                        .font(.subheadline)
                                        .foregroundStyle(.secondary)

                                    ForEach(suggestions, id: \.self) { prompt in
                                        Button {
                                            send(prompt)
                                        } label: {
                                            HStack {
                                                Text(prompt)
                                                    .font(.subheadline)
                                                    .multilineTextAlignment(.leading)
                                                Spacer()
                                                Image(systemName: "arrow.up.circle")
                                            }
                                            .padding(12)
                                            .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 12))
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                                .padding()
                            } else {
                                ForEach(store.chatMessages) { msg in
                                    HStack {
                                        if msg.role == .user { Spacer(minLength: 44) }
                                        Text(msg.text)
                                            .font(.subheadline)
                                            .padding(12)
                                            .background(
                                                msg.role == .user
                                                    ? Color.accentColor
                                                    : Color(.secondarySystemGroupedBackground),
                                                in: RoundedRectangle(cornerRadius: 16)
                                            )
                                            .foregroundStyle(msg.role == .user ? .white : .primary)
                                        if msg.role == .assistant { Spacer(minLength: 44) }
                                    }
                                    .id(msg.id)
                                }
                                if store.isSendingChat {
                                    HStack(spacing: 8) {
                                        ProgressView()
                                        Text("Thinking…")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    .padding(.leading, 4)
                                }
                            }
                        }
                        .padding()
                    }
                    .onChange(of: store.chatMessages.count) { _, _ in
                        if let last = store.chatMessages.last {
                            withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                        }
                    }
                }

                Divider()

                HStack(spacing: 10) {
                    TextField("Ask fintrack…", text: $draft, axis: .vertical)
                        .lineLimit(1...4)
                        .textFieldStyle(.roundedBorder)
                    Button {
                        send(draft)
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.title2)
                    }
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || store.isSendingChat)
                }
                .padding(.horizontal)
                .padding(.vertical, 10)
                .background(.bar)
            }
            .navigationTitle("Ask")
            .toolbar {
                if !store.chatMessages.isEmpty {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("Clear") { store.chatMessages.removeAll() }
                    }
                }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button { showCoachSheet = true } label: {
                        Label("Coach", systemImage: "sparkles")
                    }
                    Button { showSettings = true } label: {
                        Image(systemName: "gearshape")
                    }
                }
            }
            .sheet(isPresented: $showCoachSheet) {
                CoachOnboardingView()
                    .environment(store)
            }
        }
    }

    private func send(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        draft = ""
        Task { await store.sendChat(trimmed) }
    }
}
