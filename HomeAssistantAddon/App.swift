import SwiftUI

@main
struct HomeAssistantAddonApp: App {
    private enum Tab: Hashable { case servers, demo }
    @Environment(\.scenePhase) private var scenePhase
    @State private var home: HAHub
    @State private var remote: RemoteActivities
    @State private var tab = Tab.servers
    @State private var demoRoute: DemoRoute?
    @State private var wasteSchedule: HAProfile?

    init() {
        let remote = RemoteActivities.shared
        _home = State(initialValue: remote.hub)
        _remote = State(initialValue: remote)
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
            .sheet(item: $wasteSchedule) { profile in
                WasteScheduleView(profile: profile)
            }
            .task { await remote.run() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { Task { await remote.reconcile() } }
            }
            .onOpenURL { url in
                if url.scheme == "home-live", url.host == "waste" || url.host == "custom" {
                    tab = .servers
                    if url.host == "waste", url.pathComponents.count == 2 {
                        Task {
                            await home.reload()
                            wasteSchedule = remote.profile(forInstallation: url.lastPathComponent)
                        }
                    }
                    return
                }
                guard url.scheme == "home-live-demo", url.host == "activity" else { return }
                demoRoute = DemoRoute(url: url)
                tab = .demo
            }
        }
    }
}
