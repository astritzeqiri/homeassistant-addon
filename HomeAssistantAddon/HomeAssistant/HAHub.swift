import Foundation
import Observation

@MainActor
@Observable
final class HAHub {
    enum Health: Equatable {
        case idle, connecting, connected(HAAddressRole), reconnecting, signIn, error(String)

        var title: String {
            switch self {
            case .idle: "Not connected"
            case .connecting: "Connecting"
            case .connected(let role): "Connected · \(role.title)"
            case .reconnecting: "Reconnecting"
            case .signIn: "Sign-in required"
            case .error(let message): message
            }
        }
    }

    let client: HAClient
    let configuration: HAOAuthConfiguration?
    private let browser = HABrowserLogin()
    private(set) var profiles: [HAProfile] = []
    private(set) var loadError: String?
    private(set) var health: [UUID: Health] = [:]
    private(set) var states: [UUID: [String: HAEntity]] = [:]

    init(client: HAClient = HAClient(), configuration: HAOAuthConfiguration? = try? .bundled()) {
        self.client = client
        self.configuration = configuration
    }

    func reload() async {
        do {
            profiles = try await client.profiles()
            loadError = nil
        } catch { loadError = Self.message(error) }
    }

    func connect(address: String, target: HAClient.Enrollment) async throws -> HAProfile {
        let origin = try HAOrigin(address)
        guard let configuration else { throw HAError.setupRequired }
        let transaction = try await client.prepare(origin: origin, target: target, configuration: configuration)
        let callback = try await browser.run(transaction)
        let profile = try await client.connect(transaction, callback: callback, target: target)
        await reload()
        return profile
    }

    func update(_ id: UUID, role: HAAddressRole? = nil, mappings: HAMappings? = nil) async throws {
        _ = try await client.updateProfile(id, preferredRole: role, mappings: mappings)
        await reload()
    }

    func forget(_ id: UUID, endpoint: UUID? = nil) async throws {
        if endpoint == nil, let profile = profiles.first(where: { $0.id == id }), let device = profile.liveActivityDeviceID {
            // Best effort: HA ends what it can and purges this phone's tokens. An offline
            // logout leaves the binding for removal from HA administration.
            _ = try? await command(profile, "home_live_activities/device/remove", ["device_id": .string(device)])
        }
        do { try await client.forget(profile: id, endpoint: endpoint) }
        catch { await reload(); throw error }
        await reload()
    }

    func monitor(_ id: UUID) async {
        guard let configuration else { health[id] = .error(HAError.setupRequired.localizedDescription); return }
        let api = HAReadAPI(client: client, configuration: configuration)
        let clock = ContinuousClock()
        var retries = 0
        while !Task.isCancelled, let profile = profiles.first(where: { $0.id == id }) {
            let endpoints = profile.orderedEndpoints.filter { !$0.needsSignIn }
            guard !endpoints.isEmpty else { health[id] = .signIn; return }
            states[id] = [:]
            health[id] = retries == 0 ? .connecting : .reconnecting
            let started = clock.now

            for endpoint in endpoints {
                do {
                    try await api.follow(profile.mappings.watchedIDs, at: endpoint) { [weak self] in
                        await self?.setHealth(.connected(endpoint.role), for: id)
                    } onStates: { [weak self] incoming in
                        await self?.setStates(incoming, for: id)
                    }
                } catch is CancellationError { return }
                catch HAError.reauthorize { await reload() }
                catch HAError.unavailable { }
                catch {
                    guard !Task.isCancelled else { return }
                    states[id] = [:]
                    health[id] = .error(Self.message(error))
                    return
                }
                guard !Task.isCancelled else { return }
                states[id] = [:]
                health[id] = .reconnecting
            }

            if clock.now - started > .seconds(30) { retries = 0 }
            let maximum = min(pow(2.0, Double(retries)), 30)
            do { try await Task.sleep(for: .seconds(maximum + Double.random(in: 0...0.6))) }
            catch { return }
            retries = min(retries + 1, 5)
        }
    }

    func stopMonitoring(_ id: UUID) {
        health[id] = .idle
        states[id] = [:]
    }

    func catalog(_ profile: HAProfile) async throws -> HACatalog {
        try await withEndpoint(profile) { api, endpoint in try await api.catalog(at: endpoint) }
    }

    func pickups(_ profile: HAProfile) async throws -> [HAPickup] {
        try await withEndpoint(profile) { api, endpoint in try await api.pickups(for: profile, at: endpoint) }
    }

    func setLiveActivityDevice(_ id: UUID, _ deviceID: String?) async throws {
        _ = try await client.setLiveActivityDevice(id, deviceID)
        await reload()
    }

    /// Run one authenticated integration command on the first reachable verified address.
    func command(_ profile: HAProfile, _ type: String, _ fields: [String: HAJSON] = [:]) async throws -> HAJSON {
        try await withEndpoint(profile) { api, endpoint in
            let socket = try await api.client.socket(endpoint, configuration: api.configuration)
            defer { socket.close() }
            do { return try await socket.command(type, id: 1, fields: fields) }
            catch HAError.proofUnavailable { throw HAError.integrationUnavailable }
        }
    }

    func testConnection(_ profile: HAProfile) async throws -> HAAddressRole {
        try await withEndpoint(profile) { api, endpoint in
            let socket = try await api.client.socket(endpoint, configuration: api.configuration)
            socket.close()
            return endpoint.role
        }
    }

    static func message(_ error: Error) -> String {
        (error as? HAError)?.localizedDescription ?? HAError.invalidResponse.localizedDescription
    }

    private func withEndpoint<T: Sendable>(_ profile: HAProfile,
        run: (HAReadAPI, HAEndpoint) async throws -> T) async throws -> T {
        guard let configuration else { throw HAError.setupRequired }
        let api = HAReadAPI(client: client, configuration: configuration)
        var failure = HAError.reauthorize
        for endpoint in profile.orderedEndpoints where !endpoint.needsSignIn {
            do { return try await run(api, endpoint) }
            catch HAError.reauthorize { await reload(); failure = .reauthorize }
            catch HAError.unavailable { failure = .unavailable }
        }
        throw failure
    }

    private func setHealth(_ next: Health, for id: UUID) {
        if !Task.isCancelled { health[id] = next }
    }

    private func setStates(_ snapshot: [String: HAEntity], for id: UUID) {
        if !Task.isCancelled { states[id] = snapshot }
    }
}
