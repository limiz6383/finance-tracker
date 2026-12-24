import SwiftUI

struct ContentView: View {
    @Environment(AppStore.self) private var store
    @Environment(\.scenePhase) private var scenePhase
    @State private var showSettings = false

    var body: some View {
        @Bindable var bindableStore = store
        TabView {
            HomeView(showSettings: $showSettings)
                .tabItem {
                    Label("Home", systemImage: "house.fill")
                }

            SpendView(showSettings: $showSettings)
                .tabItem {
                    Label("Spend", systemImage: "creditcard.fill")
                }

            InvestView(showSettings: $showSettings)
                .tabItem {
                    Label("Invest", systemImage: "chart.line.uptrend.xyaxis")
                }

            AskView(showSettings: $showSettings)
                .tabItem {
                    Label("Ask", systemImage: "bubble.left.and.bubble.right.fill")
                }
        }
        .sheet(isPresented: $showSettings) {
            SettingsView()
                .environment(store)
        }
        .alert("Notice", isPresented: Binding(
            get: { store.errorMessage != nil },
            set: { if !$0 { store.errorMessage = nil } }
        )) {
            Button("OK", role: .cancel) { store.errorMessage = nil }
        } message: {
            Text(store.errorMessage ?? "")
        }
        .overlay(alignment: .top) {
            if let banner = store.statusBanner {
                Text(banner)
                    .font(.footnote.weight(.medium))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .background(.ultraThinMaterial, in: Capsule())
                    .shadow(radius: 4)
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .onAppear {
                        DispatchQueue.main.asyncAfter(deadline: .now() + 2.8) {
                            withAnimation {
                                if store.statusBanner == banner {
                                    store.statusBanner = nil
                                }
                            }
                        }
                    }
            }
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active {
                store.performDailyRefreshIfNeeded()
            }
        }
        .onAppear {
            store.performDailyRefreshIfNeeded()
        }
    }
}
