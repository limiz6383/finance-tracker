import SwiftUI

@main
struct FintrackApp: App {
    @State private var store = AppStore()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            Group {
                if store.isUnlocked {
                    ContentView()
                        .environment(store)
                } else {
                    VStack(spacing: 20) {
                        Image(systemName: "lock.shield.fill")
                            .font(.system(size: 56))
                            .foregroundStyle(.tint)
                        Text("fintrack is locked")
                            .font(.title2.bold())
                        if store.deviceAuthUnavailable {
                            Text("App lock requires a device passcode. Set one in iOS Settings, then try again.")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .multilineTextAlignment(.center)
                                .padding(.horizontal, 32)
                        }
                        Button("Unlock with Face ID") {
                            Task { await store.authenticate() }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    .task {
                        await store.authenticate()
                    }
                }
            }
            .onChange(of: scenePhase) { _, newPhase in
                // Relock only on .background: .inactive also fires when the Face ID
                // prompt itself appears, which would cancel the authentication.
                if newPhase == .background {
                    store.relockForBackground()
                }
            }
        }
    }
}
