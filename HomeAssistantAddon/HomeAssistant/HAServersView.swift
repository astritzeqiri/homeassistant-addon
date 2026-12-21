import SwiftUI

struct HAServersView: View {
    let home: HAHub
    @Environment(RemoteActivities.self) private var remote
    @State private var path: [UUID] = []
    @State private var onboarding = false
    @State private var added: HAProfile?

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
                        Text("Sign in to receive the Live Activities your Home Assistant designs. The Demo tab works offline.")
                    } actions: {
                        Button { onboarding = true } label: { ProminentLabel("Add server") }
                            .prominentButton()
                            .accessibilityIdentifier("ha-add-server")
                    }
                } else {
                    List(home.profiles) { profile in
                        NavigationLink(value: profile.id) {
                            ServerRow(name: profile.name, status: remote.status(for: profile))
                        }
                        .listRowBackground(Theme.row)
                    }
                    .themedList()
                    .toolbar {
                        ToolbarItem(placement: .primaryAction) {
                            Button("Add server", systemImage: "plus") { onboarding = true }
                        }
                    }
                }
            }
            .background(Theme.background.ignoresSafeArea())
            .navigationTitle("Servers")
            .navigationDestination(for: UUID.self) { id in
                HAServerView(home: home, id: id)
            }
            // Set up after the sheet has closed, so the question about notifications can appear.
            // If it fails, the server screen says why and offers to register again.
            .sheet(isPresented: $onboarding, onDismiss: {
                guard let profile = added else { return }
                added = nil
                Task { try? await remote.register(profile) }
            }) {
                HAOnboardingView(home: home, request: .new) { profile in
                    added = profile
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
                        TextField("Server address", text: $address, prompt: Text(verbatim: "https://home.example.org"))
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
                .listRowBackground(Theme.row)

                if case .reauthorize = request {} else { discoverySection }

                Section {
                    Button {
                        do { confirm = try HAOrigin(inputAddress); error = nil }
                        catch { self.error = HAHub.message(error) }
                    } label: {
                        if work != nil { ProgressView("Connecting to Home Assistant") }
                        else { Label("Continue to sign in", systemImage: "arrow.right.circle.fill") }
                    }
                    .disabled(work != nil)
                    .accessibilityIdentifier("ha-sign-in")

                    if let message = error {
                        Label(message, systemImage: "info.circle")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .accessibilityIdentifier("ha-onboarding-message")
                    }
                } footer: {
                    Text("Home Assistant opens its own sign-in page and handles your password and MFA. The app requires HTTPS and Core 2026.10 or later.")
                }

                .listRowBackground(Theme.row)
            }
            .themedList()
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
        .listRowBackground(Theme.row)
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
        } message: { Text("This removes its saved addresses from this iPhone and requests token revocation.") }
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
            // What people open this screen for comes first: is it working, and what is running.
            RemoteActivitiesSection(profile: profile)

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

            .listRowBackground(Theme.row)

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

            .listRowBackground(Theme.row)

            Section {
                Button("Sign out", role: .destructive) { confirmLogout = true }
            }

            .listRowBackground(Theme.row)
        }
        .themedList()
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

/// A server in the list: its name and whether its Live Activities work on this iPhone.
private struct ServerRow: View {
    let name: String
    let status: LiveActivityStatus

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(name).font(.headline)
            HStack(spacing: 7) {
                Circle().fill(status.color).frame(width: 8, height: 8).accessibilityHidden(true)
                Text(status.title)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(2)
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}
