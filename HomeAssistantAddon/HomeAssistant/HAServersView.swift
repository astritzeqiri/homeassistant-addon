import SwiftUI

struct HAServersView: View {
    let home: HAHub
    @State private var path: [UUID] = []
    @State private var onboarding = false

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if let error = home.loadError {
                    ContentUnavailableView {
                        Label("Servers unavailable", systemImage: "server.rack")
                    } description: { Text(error) }
                    actions: { Button("Try again") { Task { await home.reload() } } }
                } else if home.profiles.isEmpty {
                    ContentUnavailableView {
                        Label("Connect Home Assistant", systemImage: "house")
                    } description: {
                        Text("Sign in to browse entities and configure Live Activity sources. The Demo tab works offline.")
                    } actions: {
                        Button("Add server") { onboarding = true }
                            .buttonStyle(.borderedProminent)
                            .accessibilityIdentifier("ha-add-server")
                    }
                } else {
                    List(home.profiles) { profile in
                        NavigationLink(value: profile.id) {
                            VStack(alignment: .leading, spacing: 5) {
                                Text(profile.name).font(.headline)
                                Text(profile.endpoints.allSatisfy(\.needsSignIn) ? "Sign-in required" : "Home Assistant \(profile.version)")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .toolbar {
                        ToolbarItem(placement: .primaryAction) {
                            Button("Add server", systemImage: "plus") { onboarding = true }
                        }
                    }
                }
            }
            .navigationTitle("Servers")
            .navigationDestination(for: UUID.self) { id in
                HAServerView(home: home, id: id)
            }
            .sheet(isPresented: $onboarding) {
                HAOnboardingView(home: home, request: .new) { profile in
                    path.append(profile.id)
                }
            }
        }
        .task { await home.reload() }
    }
}

enum HAOnboardingRequest: Identifiable {
    case new
    case alternate(UUID, HAAddressRole)
    case reauthorize(UUID, HAEndpoint)

    var id: String {
        switch self {
        case .new: "new"
        case .alternate(let id, let role): "\(id)-\(role.rawValue)"
        case .reauthorize(_, let endpoint): endpoint.id.uuidString
        }
    }

    var title: String {
        switch self {
        case .new: "Add server"
        case .alternate: "Add second address"
        case .reauthorize: "Sign in again"
        }
    }
}

private struct HAOnboardingView: View {
    let home: HAHub
    let request: HAOnboardingRequest
    let onConnect: (HAProfile) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var role = HAAddressRole.local
    @State private var error: String?
    @State private var work: Task<Void, Never>?
    @State private var confirm: HAOrigin?
    @State private var discovery = HADiscovery()

    var body: some View {
        NavigationStack {
            Form {
                Section("Server address") {
                    if case .reauthorize(_, let endpoint) = request {
                        Text(endpoint.origin.title).textSelection(.enabled)
                    } else {
                        TextField("https://home.example.org", text: $address)
                            .keyboardType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .accessibilityLabel("HTTPS address")
                            .accessibilityIdentifier("ha-server-address")
                    }
                    if case .new = request {
                        Picker("Connection", selection: $role) {
                            ForEach(HAAddressRole.allCases) { role in Text(role.title).tag(role) }
                        }
                    }
                }

                if case .reauthorize = request {} else { discoverySection }

                Section {
                    Button {
                        do { confirm = try HAOrigin(inputAddress); error = nil }
                        catch { self.error = HAHub.message(error) }
                    } label: {
                        if work != nil { ProgressView("Connecting to Home Assistant") }
                        else { Label("Continue to sign in", systemImage: "arrow.right.circle.fill") }
                    }
                    .disabled(work != nil || home.configuration == nil)
                    .accessibilityIdentifier("ha-sign-in")

                    if let message = error ?? (home.configuration == nil ? HAError.setupRequired.localizedDescription : nil) {
                        Label(message, systemImage: "info.circle")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("ha-onboarding-message")
                    }
                } footer: {
                    Text("Home Assistant opens its own sign-in page and handles your password and MFA. The app requires HTTPS and Core 2026.10 or later.")
                }
            }
            .navigationTitle(request.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { work?.cancel(); dismiss() } } }
            .confirmationDialog("Sign in to this address?", isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }),
                                titleVisibility: .visible, presenting: confirm) { origin in
                Button("Open Home Assistant sign-in") { signIn(origin) }
                Button("Cancel", role: .cancel) {}
            } message: { origin in
                Text(origin.title)
            }
        }
        .interactiveDismissDisabled(work != nil)
        .onDisappear { discovery.stop(); work?.cancel() }
    }

    private var inputAddress: String {
        if case .reauthorize(_, let endpoint) = request { return endpoint.origin.title }
        return address
    }

    private var discoverySection: some View {
        Section("Find on your network") {
            Button(discovery.isSearching ? "Stop searching" : "Search local network", systemImage: "wifi") {
                if discovery.isSearching { discovery.stop() } else { discovery.start() }
            }
            .disabled(work != nil)
            .accessibilityIdentifier("ha-discovery")
            ForEach(discovery.suggestions) { item in
                Button {
                    address = item.origin.title
                    role = item.role
                    discovery.stop()
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(item.name)
                        Text(item.origin.title).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if let message = discovery.message {
                Text(message).font(.footnote).foregroundStyle(.secondary)
            } else if discovery.isSearching && discovery.suggestions.isEmpty {
                ProgressView("Looking for advertised HTTPS addresses")
            }
        }
    }

    private func signIn(_ origin: HAOrigin) {
        let target: HAClient.Enrollment = switch request {
        case .new: .new(role)
        case .alternate(let id, let role): .alternate(id, role)
        case .reauthorize(let profile, let endpoint): .reauthorize(profile, endpoint.id)
        }
        discovery.stop()
        work = Task {
            defer { work = nil }
            do {
                let profile = try await home.connect(address: origin.title, target: target)
                onConnect(profile)
                dismiss()
            } catch is CancellationError {} catch {
                self.error = HAHub.message(error)
            }
        }
    }
}

private struct HAServerView: View {
    let home: HAHub
    let id: UUID

    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dismiss) private var dismiss
    @State private var onboarding: HAOnboardingRequest?
    @State private var toRemove: HAEndpoint?
    @State private var confirmLogout = false
    @State private var detail: String?
    @State private var testing = false
    @State private var reconnect = 0

    private var profile: HAProfile? { home.profiles.first(where: { $0.id == id }) }
    private var health: HAHub.Health { home.health[id] ?? .idle }

    var body: some View {
        Group {
            if let profile { form(profile) }
            else { ContentUnavailableView("Server removed", systemImage: "server.rack") }
        }
        .navigationTitle(profile?.name ?? "Server")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: MonitorKey(profile: profile, active: scenePhase == .active, retry: reconnect)) {
            if scenePhase == .active, profile != nil { await home.monitor(id) }
            else { home.stopMonitoring(id) }
        }
        .onDisappear { home.stopMonitoring(id) }
        .sheet(item: $onboarding) { request in HAOnboardingView(home: home, request: request) { _ in reconnect += 1 } }
        .confirmationDialog("Sign out of Home Assistant?", isPresented: $confirmLogout, titleVisibility: .visible) {
            Button("Sign out and remove this server", role: .destructive) { remove() }
        } message: { Text("This removes its saved addresses and mappings from this iPhone and requests token revocation.") }
        .confirmationDialog("Remove this address?", isPresented: Binding(get: { toRemove != nil }, set: { if !$0 { toRemove = nil } }),
                            titleVisibility: .visible, presenting: toRemove) { endpoint in
            Button("Remove address", role: .destructive) { remove(endpoint.id) }
        }
        .alert("Home Assistant", isPresented: Binding(get: { detail != nil }, set: { if !$0 { detail = nil } })) {
            Button("OK") { if profile == nil { dismiss() } }
        } message: { Text(detail ?? "") }
    }

    private func form(_ profile: HAProfile) -> some View {
        Form {
            Section("Connection") {
                Label(health.title, systemImage: healthSymbol)
                    .accessibilityIdentifier("ha-connection-status")
                LabeledContent("Core", value: profile.version)
                LabeledContent("Time zone", value: profile.timeZone)
                Button {
                    testing = true
                    Task {
                        defer { testing = false }
                        do {
                            let role = try await home.testConnection(profile)
                            detail = "Connection verified over \(role.title.lowercased())."
                            reconnect += 1
                        } catch { detail = HAHub.message(error) }
                    }
                } label: {
                    if testing { ProgressView("Testing connection") } else { Text("Test connection") }
                }
                .disabled(testing)
            }

            Section("Addresses") {
                ForEach(profile.orderedEndpoints) { endpoint in
                    VStack(alignment: .leading, spacing: 5) {
                        LabeledContent(endpoint.role.title, value: endpoint.needsSignIn ? "Sign-in required" : "Verified")
                        Text(endpoint.origin.title).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                        if endpoint.needsSignIn {
                            Button("Sign in again") { onboarding = .reauthorize(id, endpoint) }
                        }
                        if profile.endpoints.count > 1 {
                            Button("Remove address", role: .destructive) { toRemove = endpoint }.font(.caption)
                        }
                    }
                }
                if profile.endpoints.count > 1 {
                    Picker("Preferred address", selection: Binding(get: { profile.preferredRole }, set: { role in
                        Task {
                            do { try await home.update(id, role: role) }
                            catch { detail = HAHub.message(error) }
                        }
                    })) {
                        ForEach(profile.endpoints) { Text($0.role.title).tag($0.role) }
                    }
                } else if let first = profile.endpoints.first {
                    let other: HAAddressRole = first.role == .local ? .remote : .local
                    Button("Add \(other.title.lowercased()) address") { onboarding = .alternate(id, other) }
                }
            }

            Section("Live Activity sources") {
                NavigationLink("Entity and waste mappings") { HAMappingView(home: home, profile: profile) }
                ForEach(profile.mappings.watchedIDs, id: \.self) { entityID in
                    if let state = home.states[id]?[entityID] {
                        LabeledContent(state.title, value: state.state)
                    } else {
                        LabeledContent(entityID, value: "Waiting for state")
                    }
                }
            }

            RemoteActivitiesSection(profile: profile)

            Section {
                Button("Sign out", role: .destructive) { confirmLogout = true }
            }
        }
    }

    private var healthSymbol: String {
        switch health {
        case .connected: "checkmark.circle.fill"
        case .connecting, .reconnecting: "arrow.trianglehead.clockwise"
        case .signIn, .error: "exclamationmark.circle"
        case .idle: "network"
        }
    }

    private func remove(_ endpoint: UUID? = nil) {
        Task {
            do {
                try await home.forget(id, endpoint: endpoint)
                if endpoint == nil { dismiss() }
            } catch { detail = HAHub.message(error) }
        }
    }

    private struct MonitorKey: Equatable {
        let profile: HAProfile?
        let active: Bool
        let retry: Int
    }
}
