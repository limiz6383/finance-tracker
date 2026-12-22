import SwiftUI

@main
struct FintrackApp: App {
    @State private var store = AppStore()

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
        }
    }
}
