import Foundation

actor HAClient {
    enum Enrollment: Equatable, Sendable {
        case new(HAAddressRole)
        case alternate(UUID, HAAddressRole)
        case reauthorize(UUID, UUID)
    }

    struct Session: Sendable {
        let endpoint: HAEndpoint
        let accessToken: String
        let expiration: Date
    }

    let transport: HATransport
    private let store: HASecureStore
    private var records: [HAStoredProfile]?
    private var sessions: [UUID: Session] = [:]
    private var refreshes: [UUID: Task<Session, Error>] = [:]

    init(transport: HATransport = HATransport(), store: HASecureStore = .keychain) {
        self.transport = transport
        self.store = store
    }

    func profiles() throws -> [HAProfile] { try readRecords().map(\.profile) }

    func prepare(origin: HAOrigin, target: Enrollment) async throws -> HAOAuthTransaction {
        _ = try enrollmentRecord(origin: origin, target: target)
        return try await transport.prepareOAuth(origin: origin)
    }

    func connect(_ transaction: HAOAuthTransaction, callback: URL, target: Enrollment) async throws -> HAProfile {
        let origin = transaction.origin
        let previous = try enrollmentRecord(origin: origin, target: target)
        let fields = try transaction.exchangeFields(callback: callback)
        let token = try await transport.issueToken(origin: origin, fields: fields, refreshing: false)
        guard let refresh = token.refresh_token, !refresh.isEmpty else { throw HAError.invalidResponse }

        do {
            let config = try await transport.decode(HAServerConfig.self, transport.response(origin, "/api/config", token: token.access_token))
            guard config.compatible else { throw HAError.incompatible }
            let candidate = try await transport.socket(origin: origin, token: token.access_token)
            defer { candidate.close() }
            let user = try await candidate.command("auth/current_user", id: 1)
            guard let userID = user["id"]?.string, !userID.isEmpty else { throw HAError.invalidResponse }
            if let previous, previous.userID != userID { throw HAError.differentInstallation }

            if case .alternate = target, let previous {
                try await proveSameInstallation(profile: previous.profile, candidate: candidate)
            }

            try Task.checkCancellation()
            let current = try enrollmentRecord(origin: origin, target: target)
            guard current?.userID == previous?.userID else { throw HAError.differentInstallation }

            let role: HAAddressRole
            switch target {
            case .new(let selected), .alternate(_, let selected): role = selected
            case .reauthorize(_, let id):
                guard let existing = current?.profile.endpoints.first(where: { $0.id == id }) else { throw HAError.notFound }
                role = existing.role
            }
            let endpoint = HAEndpoint(id: UUID(), origin: origin, role: role, needsSignIn: false, oauthClientID: origin.oauthClientID)
            var record = current ?? HAStoredProfile(
                profile: HAProfile(id: UUID(), name: config.location_name, version: config.version,
                                   timeZone: config.time_zone, endpoints: [], preferredRole: role),
                userID: userID, refreshTokens: [:])
            var oldRefresh: String?
            var oldID: UUID?
            if case .reauthorize(_, let id) = target {
                oldID = id
                oldRefresh = record.refreshTokens.removeValue(forKey: id)
                record.profile.endpoints.removeAll { $0.id == id }
            }
            record.profile.name = config.location_name
            record.profile.version = config.version
            record.profile.timeZone = config.time_zone
            record.profile.endpoints.append(endpoint)
            record.refreshTokens[endpoint.id] = refresh
            try saveRecord(record)
            if let oldID { invalidate(oldID) }
            sessions[endpoint.id] = Session(endpoint: endpoint, accessToken: token.access_token, expiration: .now.addingTimeInterval(token.expires_in))
            if let oldRefresh, refresh != oldRefresh { _ = await revoke(origin, oldRefresh) }
            return record.profile
        } catch {
            _ = await revoke(origin, refresh)
            throw error
        }
    }

    func updateProfile(_ profileID: UUID, preferredRole: HAAddressRole? = nil, mappings: HAMappings? = nil) throws -> HAProfile {
        guard var record = try readRecords().first(where: { $0.profile.id == profileID }) else { throw HAError.notFound }
        if let preferredRole, record.profile.endpoints.contains(where: { $0.role == preferredRole }) {
            record.profile.preferredRole = preferredRole
        }
        if let mappings { record.profile.mappings = mappings }
        try saveRecord(record)
        return record.profile
    }

    func setLiveActivityDevice(_ profileID: UUID, _ deviceID: String?, installationID: String? = nil) throws -> HAProfile {
        guard var record = try readRecords().first(where: { $0.profile.id == profileID }) else { throw HAError.notFound }
        record.profile.liveActivityDeviceID = deviceID
        record.profile.liveActivityInstallationID = installationID
        try saveRecord(record)
        return record.profile
    }

    func forget(profile id: UUID, endpoint endpointID: UUID? = nil) async throws {
        var saved = try readRecords()
        guard let index = saved.firstIndex(where: { $0.profile.id == id }) else { return }
        let endpoints = saved[index].profile.endpoints.filter { endpointID == nil || $0.id == endpointID }
        let revocations = endpoints.compactMap { endpoint in saved[index].refreshTokens[endpoint.id].map { (endpoint.origin, $0) } }
        for endpoint in endpoints { saved[index].refreshTokens.removeValue(forKey: endpoint.id) }
        saved[index].profile.endpoints.removeAll { item in endpoints.contains { $0.id == item.id } }
        if let first = saved[index].profile.endpoints.first {
            if !saved[index].profile.endpoints.contains(where: { $0.role == saved[index].profile.preferredRole }) {
                saved[index].profile.preferredRole = first.role
            }
        } else {
            saved.remove(at: index)
        }
        try persist(saved)
        for endpoint in endpoints { invalidate(endpoint.id) }
        var confirmed = true
        for (origin, refresh) in revocations {
            if !(await revoke(origin, refresh)) { confirmed = false }
        }
        if !confirmed { throw HAError.offlineLogout }
    }

    func request(_ endpoint: HAEndpoint, path: String, query: [URLQueryItem] = [], json: HAJSON? = nil) async throws -> HAHTTPResponse {
        let session = try await access(endpoint)
        let result = try await transport.response(endpoint.origin, path, query: query, token: session.accessToken, json: json)
        if result.status == 401 {
            let renewed = try await access(endpoint, rejected: session.accessToken)
            let retry = try await transport.response(endpoint.origin, path, query: query, token: renewed.accessToken, json: json)
            if retry.status == 401 {
                try expire(endpoint.id)
                throw HAError.reauthorize
            }
            return retry
        }
        return result
    }

    func socket(_ endpoint: HAEndpoint) async throws -> HASocket {
        let session = try await access(endpoint)
        do { return try await transport.socket(origin: endpoint.origin, token: session.accessToken) }
        catch HAError.reauthorize {
            let renewed = try await access(endpoint, rejected: session.accessToken)
            do { return try await transport.socket(origin: endpoint.origin, token: renewed.accessToken) }
            catch HAError.reauthorize {
                try expire(endpoint.id)
                throw HAError.reauthorize
            }
        }
    }

    private func access(_ endpoint: HAEndpoint, rejected: String? = nil) async throws -> Session {
        guard let record = try readRecords().first(where: { $0.profile.endpoints.contains { $0.id == endpoint.id && $0.origin == endpoint.origin } }),
              let clientID = record.profile.endpoints.first(where: { $0.id == endpoint.id && !$0.needsSignIn })?.oauthClientID,
              let refreshToken = record.refreshTokens[endpoint.id] else { throw HAError.reauthorize }
        if let cached = sessions[endpoint.id], cached.expiration.timeIntervalSinceNow > 30, cached.accessToken != rejected { return cached }
        if let running = refreshes[endpoint.id] { return try await running.value }
        let task = Task { try await self.refresh(endpoint, token: refreshToken, clientID: clientID) }
        refreshes[endpoint.id] = task
        return try await task.value
    }

    private func refresh(_ endpoint: HAEndpoint, token: String, clientID: String) async throws -> Session {
        defer { refreshes[endpoint.id] = nil }
        let refreshed: HATokenResponse
        do {
            refreshed = try await transport.issueToken(origin: endpoint.origin, fields: [
                "grant_type": "refresh_token", "client_id": clientID, "refresh_token": token
            ], refreshing: true)
        } catch HAError.reauthorize {
            try expire(endpoint.id, cancelRefresh: false)
            throw HAError.reauthorize
        }
        try Task.checkCancellation()
        guard var record = try readRecords().first(where: { $0.refreshTokens[endpoint.id] == token }) else { throw HAError.reauthorize }
        if let replacement = refreshed.refresh_token, !replacement.isEmpty, replacement != token {
            record.refreshTokens[endpoint.id] = replacement
            try saveRecord(record)
        }
        let session = Session(endpoint: endpoint, accessToken: refreshed.access_token, expiration: .now.addingTimeInterval(refreshed.expires_in))
        sessions[endpoint.id] = session
        return session
    }

    private func expire(_ endpointID: UUID, cancelRefresh: Bool = true) throws {
        if cancelRefresh { invalidate(endpointID) } else { sessions[endpointID] = nil }
        guard var record = try readRecords().first(where: { $0.refreshTokens[endpointID] != nil }),
              let index = record.profile.endpoints.firstIndex(where: { $0.id == endpointID }) else { return }
        record.refreshTokens.removeValue(forKey: endpointID)
        record.profile.endpoints[index].needsSignIn = true
        try saveRecord(record)
    }

    private func invalidate(_ id: UUID) {
        sessions[id] = nil
        refreshes.removeValue(forKey: id)?.cancel()
    }

    private func proveSameInstallation(profile: HAProfile, candidate: HASocket) async throws {
        guard let endpoint = profile.orderedEndpoints.first(where: { !$0.needsSignIn }) else { throw HAError.reauthorize }
        let reference = try await socket(endpoint)
        defer { reference.close() }
        let issued = try await reference.command("home_live_activities/create_endpoint_proof", id: 1)
        guard let id = issued["proof_id"]?.string, let expected = issued["value"]?.string else { throw HAError.invalidResponse }
        do {
            let result = try await candidate.command("home_live_activities/consume_endpoint_proof", id: 2, fields: ["proof_id": .string(id)])
            guard result["value"]?.string == expected else { throw HAError.differentInstallation }
        } catch HAError.notFound { throw HAError.differentInstallation }
    }

    private func revoke(_ origin: HAOrigin, _ refresh: String) async -> Bool {
        guard let result = try? await transport.response(origin, "/auth/revoke", form: ["token": refresh]) else { return false }
        return result.status == 200
    }

    private func enrollmentRecord(origin: HAOrigin, target: Enrollment) throws -> HAStoredProfile? {
        let saved = try readRecords()
        switch target {
        case .new:
            guard !saved.contains(where: { $0.profile.endpoints.contains { $0.origin == origin } }) else { throw HAError.alreadyConnected }
            return nil
        case .alternate(let id, let role):
            guard let record = saved.first(where: { $0.profile.id == id }) else { throw HAError.notFound }
            guard !saved.contains(where: { $0.profile.endpoints.contains { $0.origin == origin } }),
                  !record.profile.endpoints.contains(where: { $0.role == role }) else { throw HAError.alreadyConnected }
            return record
        case .reauthorize(let id, let endpointID):
            guard let record = saved.first(where: { $0.profile.id == id }),
                  record.profile.endpoints.contains(where: { $0.id == endpointID && $0.origin == origin }) else { throw HAError.notFound }
            return record
        }
    }

    private func readRecords() throws -> [HAStoredProfile] {
        if let records { return records }
        var loaded = try store.load()
        // Earlier development builds issued tokens to the hosted OAuth client.
        // Keep their profiles and tokens so reauthorization can revoke the old login.
        for index in loaded.indices {
            for endpoint in loaded[index].profile.endpoints.indices
            where loaded[index].profile.endpoints[endpoint].oauthClientID == nil {
                loaded[index].profile.endpoints[endpoint].needsSignIn = true
            }
        }
        records = loaded
        return loaded
    }

    private func saveRecord(_ record: HAStoredProfile) throws {
        var saved = try readRecords()
        if let index = saved.firstIndex(where: { $0.profile.id == record.profile.id }) { saved[index] = record }
        else { saved.append(record) }
        try persist(saved)
    }

    private func persist(_ saved: [HAStoredProfile]) throws {
        try store.save(saved)
        records = saved
    }
}
