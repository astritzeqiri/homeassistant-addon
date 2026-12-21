import SwiftUI

@main
struct HomeAssistantAddonApp: App {
    private enum Tab: Hashable { case servers, demo }
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @Environment(\.scenePhase) private var scenePhase
    @State private var home: HAHub
    @State private var remote: RemoteActivities
    @State private var tab = Tab.servers
    @State private var demoRoute: DemoRoute?
    @Environment(\.openURL) private var openURL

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
            .tint(Theme.accent)
            .environment(remote)
            .alert("Notifications from Home Assistant", isPresented: $remote.explainNotifications) {
                Button("Continue") { Task { await remote.allowNotifications() } }
            } message: {
                Text("Your automations can send notifications to this iPhone, such as when a door is left open. iOS asks for your permission next.")
            }
            .task { await remote.run() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active { Task { await remote.reconcile() } }
            }
            .onChange(of: remote.pendingDestination) { _, url in
                guard let url else { return }
                tab = .servers
                openDestination(url)
                remote.clearPendingDestination()
            }
            .onOpenURL { url in
                if url.scheme == "home-live", url.host == "open" {
                    tab = .servers
                    let query = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
                    let installation = query.first { $0.name == "installation" }?.value
                    let link = query.first { $0.name == "url" }?.value
                    Task {
                        await home.reload()
                        if let destination = remote.destination(installation: installation, link: link) {
                            openDestination(destination)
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

    private func openDestination(_ destination: HANavigation) {
        openURL(destination.url) { opened in
            if !opened, let fallback = destination.fallbackURL {
                openURL(fallback)
            }
        }
    }
}
