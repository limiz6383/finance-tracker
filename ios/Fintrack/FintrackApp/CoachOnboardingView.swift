import SwiftUI

struct CoachOnboardingView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.dismiss) private var dismiss

    @State private var messages: [ChatMessage] = []
    @State private var draft: String = ""
    @State private var isThinking: Bool = false
    @State private var guidedSession = GoalCoachEngine.GuidedSession()
    @State private var proposedPlan: CoachPlan?
    @State private var showPlanReview: Bool = false
    @State private var useAICoach: Bool = false

    private var userTurnCount: Int {
        messages.filter { $0.role == .user }.count
    }

    private var currentSuggestions: [String] {
        if proposedPlan != nil { return [] }
        if useAICoach {
            return userTurnCount == 0 ? GoalCoachEngine.openingSuggestions : []
        }
        return guidedSession.step.suggestions
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                // Mode header pill
                HStack(spacing: 10) {
                    Image(systemName: useAICoach ? "sparkles" : "person.crop.circle.badge.checkmark")
                        .foregroundStyle(useAICoach ? .purple : .accentColor)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(useAICoach ? "AI Financial Coach" : "Guided Financial Coach (Offline)")
                            .font(.caption.weight(.semibold))
                        Text(
                            useAICoach
                                ? "Powered by Claude with your on-device numbers. Ask anything or answer at your own pace."
                                : "6 quick questions to map out your goals & rules. Add an Anthropic key in Settings for free-form AI coaching."
                        )
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .padding(.horizontal)
                .padding(.vertical, 10)
                .background(Color(.secondarySystemGroupedBackground))

                Divider()

                // Chat transcript
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 12) {
                            ForEach(messages) { msg in
                                HStack(alignment: .top, spacing: 8) {
                                    if msg.role == .user {
                                        Spacer(minLength: 44)
                                    } else {
                                        Image(systemName: "sparkles")
                                            .font(.caption)
                                            .foregroundStyle(.white)
                                            .frame(width: 26, height: 26)
                                            .background(Color.accentColor, in: Circle())
                                            .padding(.top, 2)
                                    }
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
                                    if msg.role == .assistant {
                                        Spacer(minLength: 36)
                                    }
                                }
                                .id(msg.id)
                            }

                            if isThinking {
                                HStack(spacing: 8) {
                                    ProgressView()
                                    Text("Coach is thinking…")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                .padding(.leading, 34)
                            }

                            // Quick-reply chips
                            if !currentSuggestions.isEmpty && !isThinking {
                                VStack(alignment: .leading, spacing: 6) {
                                    Text("Quick replies")
                                        .font(.caption2.weight(.medium))
                                        .foregroundStyle(.secondary)
                                        .padding(.leading, 4)

                                    ForEach(currentSuggestions, id: \.self) { chip in
                                        Button {
                                            send(chip)
                                        } label: {
                                            HStack {
                                                Text(chip)
                                                    .font(.subheadline)
                                                    .multilineTextAlignment(.leading)
                                                Spacer()
                                                Image(systemName: "arrow.up.circle")
                                                    .foregroundStyle(.tint)
                                            }
                                            .padding(.horizontal, 12)
                                            .padding(.vertical, 9)
                                            .background(
                                                Color.accentColor.opacity(0.08),
                                                in: RoundedRectangle(cornerRadius: 12)
                                            )
                                        }
                                        .buttonStyle(.plain)
                                    }
                                }
                                .padding(.top, 4)
                            }

                            // Plan ready card
                            if let plan = proposedPlan {
                                VStack(alignment: .leading, spacing: 10) {
                                    HStack(spacing: 8) {
                                        Image(systemName: "checkmark.seal.fill")
                                            .foregroundStyle(.green)
                                        Text("Your Financial Plan is Ready")
                                            .font(.headline)
                                    }

                                    if !plan.summary.isEmpty {
                                        Text(plan.summary)
                                            .font(.subheadline)
                                            .foregroundStyle(.secondary)
                                    }

                                    VStack(alignment: .leading, spacing: 4) {
                                        Label("Goal: \(plan.primaryGoal)", systemImage: "target")
                                        Label(
                                            "Safety net: \(Int(plan.emergencyFundMonths)) months cash • \(plan.riskTolerance.displayName) (\(plan.horizonYears)yr)",
                                            systemImage: "shield.lefthalf.filled"
                                        )
                                        Label(
                                            "Invest \(Int((plan.investShareOfSurplus * 100).rounded()))% of monthly surplus",
                                            systemImage: "chart.line.uptrend.xyaxis"
                                        )
                                        if !plan.plannedExpenses.isEmpty {
                                            Label(
                                                "\(plan.plannedExpenses.count) upcoming planned expense\(plan.plannedExpenses.count == 1 ? "" : "s") tracked — cash is reserved for those due within 12 months",
                                                systemImage: "calendar"
                                            )
                                        }
                                    }
                                    .font(.caption)
                                    .foregroundStyle(.primary)

                                    HStack(spacing: 10) {
                                        Button {
                                            store.applyCoachPlan(plan)
                                            dismiss()
                                        } label: {
                                            Text("Save to My Profile")
                                                .frame(maxWidth: .infinity)
                                        }
                                        .buttonStyle(.borderedProminent)

                                        Button("Review & Edit") {
                                            showPlanReview = true
                                        }
                                        .buttonStyle(.bordered)
                                    }
                                }
                                .padding(14)
                                .background(
                                    Color.green.opacity(0.08),
                                    in: RoundedRectangle(cornerRadius: 16)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 16)
                                        .stroke(Color.green.opacity(0.28), lineWidth: 1)
                                )
                                .id("plan-ready-card")
                            }
                        }
                        .padding()
                    }
                    .onChange(of: messages.count) { _, _ in
                        if let last = messages.last {
                            withAnimation { proxy.scrollTo(last.id, anchor: .bottom) }
                        }
                    }
                    .onChange(of: proposedPlan != nil) { _, hasPlan in
                        if hasPlan {
                            withAnimation { proxy.scrollTo("plan-ready-card", anchor: .bottom) }
                        }
                    }
                }

                // Optional AI wrap-up bar
                if useAICoach && proposedPlan == nil && userTurnCount >= 2 && !isThinking {
                    HStack {
                        Text("Ready to turn this into your plan?")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer()
                        Button("Build My Plan") {
                            requestWrapUp()
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.small)
                    }
                    .padding(.horizontal)
                    .padding(.vertical, 8)
                    .background(Color(.secondarySystemGroupedBackground))
                }

                Divider()

                // Composer
                HStack(spacing: 10) {
                    TextField(
                        proposedPlan == nil ? "Reply to your coach…" : "Ask to tweak anything…",
                        text: $draft,
                        axis: .vertical
                    )
                    .lineLimit(1...4)
                    .textFieldStyle(.roundedBorder)

                    Button {
                        send(draft)
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.title2)
                    }
                    .disabled(draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isThinking)
                }
                .padding(.horizontal)
                .padding(.vertical, 10)
                .background(.bar)
            }
            .navigationTitle("Financial Coach")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Close") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Restart") {
                        startConversation()
                    }
                    .disabled(isThinking)
                }
            }
            .onAppear {
                if messages.isEmpty {
                    startConversation()
                }
            }
            .sheet(isPresented: $showPlanReview) {
                if let plan = proposedPlan {
                    CoachPlanReviewSheet(plan: plan) { edited in
                        store.applyCoachPlan(edited)
                        showPlanReview = false
                        dismiss()
                    }
                }
            }
        }
    }

    private func startConversation() {
        useAICoach = store.hasAPIKey
        guidedSession = GoalCoachEngine.GuidedSession()
        proposedPlan = nil
        draft = ""
        let snap = store.coachFinancialSnapshot()
        let greeting = GoalCoachEngine.openingMessage(
            hasFinancialData: snap.hasData,
            netWorthSummary: snap.summaryLine
        )
        messages = [ChatMessage(role: .assistant, text: greeting)]
    }

    private func send(_ rawText: String) {
        let trimmed = rawText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isThinking else { return }
        draft = ""
        messages.append(ChatMessage(role: .user, text: trimmed))

        if !useAICoach {
            let response = guidedSession.advance(with: trimmed)
            messages.append(ChatMessage(role: .assistant, text: response.visibleMessage))
            if let plan = response.extractedPlan {
                proposedPlan = plan
            }
            return
        }

        isThinking = true
        let snapshotMessages = messages
        Task {
            defer { isThinking = false }
            do {
                let response = try await store.sendCoachTurn(messages: snapshotMessages, forceWrapUp: false)
                messages.append(ChatMessage(role: .assistant, text: response.visibleMessage))
                if let plan = response.extractedPlan {
                    proposedPlan = plan
                }
            } catch {
                messages.append(
                    ChatMessage(
                        role: .assistant,
                        text: "I couldn't reach Claude right now (\(error.localizedDescription)). You can retry, or tap Restart to continue in offline Guided mode."
                    )
                )
            }
        }
    }

    private func requestWrapUp() {
        guard useAICoach, !isThinking else { return }
        isThinking = true
        messages.append(ChatMessage(role: .user, text: "That covers it — please summarize my financial goal and build my plan."))
        let snapshotMessages = messages
        Task {
            defer { isThinking = false }
            do {
                let response = try await store.sendCoachTurn(messages: snapshotMessages, forceWrapUp: true)
                messages.append(ChatMessage(role: .assistant, text: response.visibleMessage))
                if let plan = response.extractedPlan {
                    proposedPlan = plan
                }
            } catch {
                messages.append(
                    ChatMessage(
                        role: .assistant,
                        text: "Couldn't finalize right now: \(error.localizedDescription)"
                    )
                )
            }
        }
    }
}

private struct CoachPlanReviewSheet: View {
    @Environment(\.dismiss) private var dismiss
    @State private var plan: CoachPlan
    let onSave: (CoachPlan) -> Void

    init(plan: CoachPlan, onSave: @escaping (CoachPlan) -> Void) {
        self._plan = State(initialValue: plan)
        self.onSave = onSave
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Goal & Horizon") {
                    TextField("Primary goal", text: $plan.primaryGoal, axis: .vertical)
                        .lineLimit(1...3)
                    Picker("Risk Tolerance", selection: $plan.riskTolerance) {
                        ForEach(RiskTolerance.allCases) { risk in
                            Text(risk.displayName).tag(risk)
                        }
                    }
                    Stepper("Horizon: \(plan.horizonYears) years", value: $plan.horizonYears, in: 1...50)
                }

                Section("Cash Buffer & Surplus") {
                    Stepper(
                        "Emergency Fund: \(Int(plan.emergencyFundMonths)) months",
                        value: $plan.emergencyFundMonths,
                        in: 1...24,
                        step: 1
                    )
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text("Invest Share of Surplus")
                            Spacer()
                            Text("\(Int((plan.investShareOfSurplus * 100).rounded()))%")
                                .fontWeight(.semibold)
                        }
                        Slider(value: $plan.investShareOfSurplus, in: 0...1, step: 0.05)
                    }
                    Toggle("Long-Term Gains Only (>1 yr)", isOn: $plan.longTermOnly)
                }

                if !plan.plannedExpenses.isEmpty {
                    Section("Planned Expenses") {
                        ForEach(Array(plan.plannedExpenses.enumerated()), id: \.offset) { _, exp in
                            HStack {
                                VStack(alignment: .leading) {
                                    Text(exp.title)
                                        .font(.subheadline.weight(.medium))
                                    if !exp.targetDate.isEmpty {
                                        Text(exp.targetDate)
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                                Spacer()
                                Text(MoneyFormatter.format(exp.toPlannedExpense().amountCents))
                                    .font(.subheadline.weight(.semibold))
                            }
                        }
                        .onDelete { offsets in
                            plan.plannedExpenses.remove(atOffsets: offsets)
                        }
                    }
                }

                Section("Generated Personal Context (me.md)") {
                    TextEditor(text: $plan.meMarkdown)
                        .font(.footnote)
                        .frame(minHeight: 180)
                }
            }
            .navigationTitle("Review Your Plan")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Back") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Save") {
                        onSave(plan)
                    }
                    .fontWeight(.semibold)
                }
            }
        }
    }
}
