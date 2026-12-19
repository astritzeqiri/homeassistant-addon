import SwiftUI

@main
struct HomeAssistantAddonApp: App {
    private enum Tab: Hashable { case servers, demo }
    @Environment(\.scenePhase) private var scenePhase
    @State private var home: HAHub
    @State private var remote: RemoteActivities
    @State private var tab = Tab.servers
    @State private var demoRoute: DemoRoute?

    init() {
        let hub = HAHub()
        _home = State(initialValue: hub)
        _remote = State(initialValue: RemoteActivities(hub: hub))
    }

    var body: some Scene {
        WindowGroup {
            TabView(selection: $tab) {
                HAServersView(home: home)
                    .tabItem { Label("Servers", systemImage: "server.rack") }
                    .tag(Tab.servers)
                RootView(route: demoRoute)
                    .tabItem { Label("Demo", systemImage: "rectangle.inset.filled.and.person.filled") }
                    .tag(Tab.demo)
            }
            .environment(remote)
            .task { await remote.run() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { Task { await remote.reconcile() } }
            }
            .onOpenURL { url in
                if url.scheme == "home-live", url.host == "waste" || url.host == "custom" {
                    tab = .servers
                    return
                }
                guard url.scheme == "home-live-demo", url.host == "activity" else { return }
                demoRoute = DemoRoute(url: url)
                tab = .demo
            }
        }
    }
}
