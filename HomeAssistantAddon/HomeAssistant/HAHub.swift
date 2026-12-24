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
    private let browser = HABrowserLogin()
    private(set) var profiles: [HAProfile] = []
    private(set) var loadError: String?
    private(set) var health: [UUID: Health] = [:]

    /// An authenticated connection kept open for a moment, so one sync does not sign in for every command.
    private final class Line {
        let endpoint: HAEndpoint
        let socket: HASocket
        var lastID = 0
        var idleSince = ContinuousClock.now

        init(endpoint: HAEndpoint, socket: HASocket) {
            self.endpoint = endpoint
            self.socket = socket
        }
    }

    private static let idleLimit = Duration.seconds(5)
    /// Afterwards the preferred address is tried first again, for example back on the home network.
    private static let workingLimit = Duration.seconds(600)
    @ObservationIgnored private var idle: [UUID: Line] = [:]
    @ObservationIgnored private var working: [UUID: (endpoint: UUID, since: ContinuousClock.Instant)] = [:]

    @ObservationIgnored private let originsFile: URL?

    init(client: HAClient = HAClient(), originsFile: URL? = nil) {
        self.client = client
        self.originsFile = originsFile
    }

    func reload() async {
        do {
            profiles = try await client.profiles()
            loadError = nil
            shareOrigins()
        } catch { loadError = Self.message(error) }
    }

    /// Lets the notification extension load pictures from the addresses this app has verified.
    private func shareOrigins() {
        var origins: [String: [URL]] = [:]
        for profile in profiles {
            guard let installation = profile.liveActivityInstallationID else { continue }
            origins[installation, default: []] += profile.orderedEndpoints.map(\.origin.url)
        }
        RichNotification.save(origins, file: originsFile)
    }

    func connect(address: String, target: HAClient.Enrollment) async throws -> HAProfile {
        let origin = try HAOrigin(address)
        let transaction = try await client.prepare(origin: origin, target: target)
        let callback = try await browser.run(transaction)
        let profile = try await client.connect(transaction, callback: callback, target: target)
        await reload()
        return profile
    }

    func update(_ id: UUID, role: HAAddressRole? = nil) async throws {
        _ = try await client.updateProfile(id, preferredRole: role)
        working[id] = nil
        closeIdle(id)
        await reload()
    }

    func forget(_ id: UUID, endpoint: UUID? = nil) async throws {
        if endpoint == nil, let installation = profiles.first(where: { $0.id == id })?.liveActivityInstallationID {
            ActivityImages.remove(installation: installation)
        }
        if endpoint == nil, let profile = profiles.first(where: { $0.id == id }), let device = profile.liveActivityDeviceID {
            // Best effort: HA ends what it can and purges this phone's tokens. An offline
            // logout leaves the binding for removal from HA administration.
            _ = try? await command(profile, "home_live_activities/device/remove", ["device_id": .string(device)])
        }
        closeIdle(id)
        do { try await client.forget(profile: id, endpoint: endpoint) }
        catch { await reload(); throw error }
        await reload()
    }

    func monitor(_ id: UUID) async {
        let clock = ContinuousClock()
        var retries = 0
        while !Task.isCancelled, let profile = profiles.first(where: { $0.id == id }) {
            let endpoints = endpoints(for: profile)
            guard !endpoints.isEmpty else { health[id] = .signIn; return }
            health[id] = retries == 0 ? .connecting : .reconnecting
            let started = clock.now
            var addressFailures: [HAError] = []

            for endpoint in endpoints {
                do {
                    try await hold(endpoint, of: profile)
                } catch is CancellationError { return }
                catch HAError.reauthorize { await reload() }
                catch HAError.unavailable { }
                catch let error as HAError where error.isAddressFailure { addressFailures.append(error) }
                catch {
                    guard !Task.isCancelled else { return }
                    health[id] = .error(Self.message(error))
                    return
                }
                guard !Task.isCancelled else { return }
                missed(endpoint, of: id)
                health[id] = .reconnecting
            }

            // Retrying cannot fix an untrusted address, unless another one may come back.
            if let failure = addressFailures.last, addressFailures.count == endpoints.count {
                health[id] = .error(Self.message(failure))
                return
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
    }

    /// Keep one connection open to show whether this address is reachable, until it fails.
    private func hold(_ endpoint: HAEndpoint, of profile: HAProfile) async throws {
        let socket = try await client.socket(endpoint)
        defer { socket.close() }
        reached(endpoint, of: profile)
        if !Task.isCancelled { health[profile.id] = .connected(endpoint.role) }
        let heartbeat = Task {
            do {
                var id = 0
                while !Task.isCancelled {
                    try await Task.sleep(for: .seconds(25))
                    id += 1
                    try await socket.send(["id": .number(Double(id)), "type": .string("ping")])
                }
            } catch { socket.close() }
        }
        defer { heartbeat.cancel() }
        while !Task.isCancelled { _ = try await socket.receive(timeout: .seconds(65)) }
    }

    func setLiveActivityDevice(_ id: UUID, _ deviceID: String?, installationID: String? = nil) async throws {
        _ = try await client.setLiveActivityDevice(id, deviceID, installationID: installationID)
        await reload()
    }

    /// Run one authenticated integration command on the first reachable verified address.
    /// A command that must not run twice sets ``mayChangeState`` or turns off ``reuse``: only a
    /// repeatable one is sent again when a kept connection turns out to be gone.
    func command(_ profile: HAProfile, _ type: String, _ fields: [String: HAJSON] = [:],
                 mayChangeState: Bool = false, reuse: Bool = true) async throws -> HAJSON {
        if reuse, !mayChangeState, let line = takeIdle(profile) {
            do { return try await send(type, fields, on: line, for: profile.id, mayChangeState: false) }
            catch HAError.unavailable {}
        }
        return try await withConnection(profile) { line in
            try await send(type, fields, on: line, for: profile.id, mayChangeState: mayChangeState)
        }
    }

    func testConnection(_ profile: HAProfile) async throws -> HAAddressRole {
        working[profile.id] = nil // Test the preferred address, not the one that worked last.
        return try await withConnection(profile) { line in
            line.socket.close()
            return line.endpoint.role
        }
    }

    static func message(_ error: Error) -> String {
        (error as? HAError)?.localizedDescription ?? HAError.invalidResponse.localizedDescription
    }

    /// Verified addresses in the order to try them: the one that worked last, then the preferred one.
    func endpoints(for profile: HAProfile) -> [HAEndpoint] {
        let usable = profile.orderedEndpoints.filter { !$0.needsSignIn }
        guard let last = working[profile.id], ContinuousClock.now - last.since < Self.workingLimit,
              let first = usable.first(where: { $0.id == last.endpoint }) else {
            working[profile.id] = nil
            return usable
        }
        return [first] + usable.filter { $0.id != first.id }
    }

    private func reached(_ endpoint: HAEndpoint, of profile: HAProfile) {
        if endpoint.id == profile.orderedEndpoints.first(where: { !$0.needsSignIn })?.id { working[profile.id] = nil }
        else if working[profile.id]?.endpoint != endpoint.id { working[profile.id] = (endpoint.id, .now) }
    }

    private func missed(_ endpoint: HAEndpoint, of id: UUID) {
        if working[id]?.endpoint == endpoint.id { working[id] = nil }
    }

    private func withConnection<T: Sendable>(_ profile: HAProfile, run: (Line) async throws -> T) async throws -> T {
        var failure = HAError.reauthorize
        for endpoint in endpoints(for: profile) {
            do {
                let line = Line(endpoint: endpoint, socket: try await client.socket(endpoint))
                reached(endpoint, of: profile)
                return try await run(line)
            }
            catch HAError.reauthorize { await reload(); failure = .reauthorize }
            catch HAError.unavailable { failure = .unavailable }
            catch let error as HAError where error.isAddressFailure { failure = error }
            missed(endpoint, of: profile.id)
        }
        throw failure
    }

    private func send(_ type: String, _ fields: [String: HAJSON], on line: Line, for id: UUID,
                      mayChangeState: Bool) async throws -> HAJSON {
        line.lastID += 1
        do {
            let result = try await line.socket.command(type, id: line.lastID, fields: fields)
            keep(line, for: id)
            return result
        } catch let error as HAError where [.proofUnavailable, .forbidden, .notFound].contains(error) {
            keep(line, for: id) // Home Assistant answered, so the connection itself is fine.
            throw error == .proofUnavailable ? HAError.integrationUnavailable : error
        } catch {
            line.socket.close()
            if mayChangeState, let error = error as? HAError, error == .unavailable || error == .invalidResponse {
                throw HAError.commandUncertain
            }
            throw error
        }
    }

    /// Hand out the idle connection for one command at a time. A second command that overlaps it,
    /// such as a button press during a slow sync, opens its own instead of waiting.
    private func takeIdle(_ profile: HAProfile) -> Line? {
        guard let line = idle.removeValue(forKey: profile.id) else { return nil }
        // iOS may have suspended the app since, so the timer that closes it may not have run.
        guard ContinuousClock.now - line.idleSince < Self.idleLimit else {
            line.socket.close()
            return nil
        }
        return line
    }

    private func keep(_ line: Line, for id: UUID) {
        let known = profiles.first { $0.id == id }?.endpoints.contains { $0.id == line.endpoint.id && !$0.needsSignIn } ?? false
        guard known, idle[id] == nil else { line.socket.close(); return }
        let since = ContinuousClock.now
        line.idleSince = since
        idle[id] = line
        Task {
            try? await Task.sleep(for: Self.idleLimit)
            if idle[id] === line, line.idleSince == since { closeIdle(id) }
        }
    }

    private func closeIdle(_ id: UUID) {
        idle.removeValue(forKey: id)?.socket.close()
    }
}
