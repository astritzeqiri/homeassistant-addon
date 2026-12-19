import CryptoKit
import Foundation
import Testing
@testable import HomeAssistantAddon

struct HomeAssistantConnectionTests {
    @Test func validatesOriginAndOAuthCallback() throws {
        let origin = try HAOrigin(" https://HOME.example.org:443/ ")
        #expect(origin.title == "https://home.example.org")
        for invalid in ["http://home.example.org", "https://user@home.example.org", "https://home.example.org/path", "https://home.example.org?next=x"] {
            #expect(throws: HAError.invalidAddress) { try HAOrigin(invalid) }
        }

        let now = Date(timeIntervalSince1970: 100)
        let transaction = try HAOAuthTransaction(origin: origin, now: now)
        let request = try #require(URLComponents(url: transaction.authorizationURL, resolvingAgainstBaseURL: false))
        let query = Dictionary(uniqueKeysWithValues: (request.queryItems ?? []).compactMap { item in item.value.map { (item.name, $0) } })
        #expect(query["code_challenge_method"] == "S256")
        #expect(query["client_id"] == "https://home.example.org/home_live_activities_ios")
        #expect(query["redirect_uri"] == "https://home.example.org/home_live_activities_ios/callback")
        let state = try #require(query["state"])
        let callback = try #require(URL(string: "https://home.example.org/home_live_activities_ios/callback?state=\(state)&code=fixture-code"))
        let fields = try transaction.exchangeFields(callback: callback, now: now)
        let verifier = try #require(fields["code_verifier"])
        let digest = Data(SHA256.hash(data: Data(verifier.utf8))).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
        #expect(digest == query["code_challenge"])
        #expect(fields["code"] == "fixture-code")
        #expect(fields["redirect_uri"] == nil)
        #expect(throws: HAError.invalidCallback) { try transaction.exchangeFields(callback: callback, now: now.addingTimeInterval(601)) }
        for prefix in ["https://other.example.org/home_live_activities_ios/callback", "https://home.example.org/home_live_activities_ios/%63allback", "https://home.example.org:8123/home_live_activities_ios/callback"] {
            let wrong = try #require(URL(string: "\(prefix)?state=\(state)&code=fixture-code"))
            #expect(throws: HAError.invalidCallback) { try transaction.exchangeFields(callback: wrong, now: now) }
        }
        for tail in ["state=wrong&code=x", "state=\(state)&state=\(state)&code=x", "state=\(state)&code=x&code=y"] {
            let wrong = try #require(URL(string: "https://home.example.org/home_live_activities_ios/callback?\(tail)"))
            #expect(throws: HAError.invalidCallback) { try transaction.exchangeFields(callback: wrong, now: now) }
        }
    }

    @Test func socketHandshakeAcceptsTheSchemeURLSessionReports() throws {
        let destination = try HAOrigin("https://home.example.org:8123").socketURL()
        #expect(destination.absoluteString == "wss://home.example.org:8123/api/websocket")
        // URLSessionWebSocketTask.currentRequest carries https, not wss, for the same address.
        #expect(HATransport.isSameSocket(URL(string: "https://home.example.org:8123/api/websocket"), destination))
        #expect(HATransport.isSameSocket(destination, destination))
        for moved in ["https://other.example.org:8123/api/websocket", "https://home.example.org/api/websocket",
                      "https://home.example.org:8123/auth/login", "http://home.example.org:8123/api/websocket"] {
            #expect(!HATransport.isSameSocket(URL(string: moved), destination), "\(moved)")
        }
        #expect(!HATransport.isSameSocket(nil, destination))
    }

    @Test func requiresS256AndSameOriginMetadata() async throws {
        let origin = try HAOrigin("https://home.example.org:8123")
        let good = HATransport { _ in Self.metadata(host: "home.example.org:8123", s256: true) }
        let transaction = try await good.prepareOAuth(origin: origin)
        #expect(transaction.callback.absoluteString == "https://home.example.org:8123/home_live_activities_ios/callback")
        let relative = HATransport { _ in Self.metadata(authorization: "/auth/authorize", token: "/auth/token", s256: true) }
        let relativeTransaction = try await relative.prepareOAuth(origin: origin)
        #expect(relativeTransaction.authorizationURL.host == "home.example.org")
        #expect(relativeTransaction.authorizationURL.port == 8123)
        let old = HATransport { _ in Self.metadata(host: "home.example.org:8123", s256: false) }
        await #expect(throws: HAError.incompatible) { try await old.prepareOAuth(origin: origin) }
        let wrong = HATransport { _ in Self.metadata(host: "other.example.org:8123", s256: true) }
        await #expect(throws: HAError.invalidResponse) { try await wrong.prepareOAuth(origin: origin) }
        for endpoint in ["//other.example.org/auth/token", "/auth/token?extra=1", "/auth/other", "/auth/%74oken"] {
            let invalid = HATransport { _ in Self.metadata(authorization: "/auth/authorize", token: endpoint, s256: true) }
            await #expect(throws: HAError.invalidResponse) { try await invalid.prepareOAuth(origin: origin) }
        }
    }

    @Test func refreshCoalescesAndCredentialsStayOnTheirOrigin() async throws {
        let fixture = try Fixture()
        let router = OAuthFixtureTransport()
        let client = fixture.client(router)
        async let first = client.request(fixture.local, path: "/api/config")
        async let second = client.request(fixture.local, path: "/api/config")
        let (one, two) = try await (first, second)
        #expect(one.status == 200 && two.status == 200)
        _ = try await client.request(fixture.remote, path: "/api/config")
        let mismatch = HAEndpoint(id: fixture.local.id, origin: fixture.remote.origin, role: .local, needsSignIn: false)
        await #expect(throws: HAError.reauthorize) { try await client.request(mismatch, path: "/api/config") }
        let observed = await router.calls
        #expect(observed.filter { $0 == "home.example.org:/auth/token" }.count == 1)
        #expect(observed.filter { $0 == "remote.example.org:/auth/token" }.count == 1)
        #expect(observed.filter { $0.hasSuffix(":/api/config") }.count == 3)
    }

    @Test func hostedClientSessionsCanBeReauthorizedWithoutLosingTheirProfile() async throws {
        let fixture = try Fixture(useHostedClient: true)
        let router = OAuthFixtureTransport()
        let client = fixture.client(router)
        let profiles = try await client.profiles()
        #expect(profiles.first?.endpoints.map(\.needsSignIn) == [true, true])
        await #expect(throws: HAError.reauthorize) { try await client.request(fixture.local, path: "/api/config") }
        #expect(await router.calls.isEmpty)
        try await client.forget(profile: try #require(profiles.first?.id))
        #expect(await router.calls.count == 2)
    }

    @Test func retriesOneUnauthorizedReadAndThenRequiresSignIn() async throws {
        let fixture = try Fixture()
        let router = OAuthFixtureTransport(apiStatus: 401)
        let client = fixture.client(router)
        await #expect(throws: HAError.reauthorize) { try await client.request(fixture.local, path: "/api/config") }
        await #expect(throws: HAError.reauthorize) { try await client.request(fixture.local, path: "/api/config") }
        let observed = await router.calls
        #expect(observed.count == 4)
        let profiles = try await client.profiles()
        #expect(profiles.first?.endpoints.first(where: { $0.id == fixture.local.id })?.needsSignIn == true)
    }

    @Test func redirectResponseDoesNotSupplyASecondRequest() async throws {
        let fixture = try Fixture()
        let router = OAuthFixtureTransport(apiStatus: 302)
        let client = fixture.client(router)
        await #expect(throws: HAError.redirect) { try await client.request(fixture.local, path: "/api/config") }
        let observed = await router.calls
        #expect(observed == ["home.example.org:/auth/token", "home.example.org:/api/config"])
    }

    @Test func logoutClearsSavedRoutesEvenIfOneRevocationCannotBeConfirmed() async throws {
        let fixture = try Fixture()
        let router = OAuthFixtureTransport(revokeRemoteStatus: 503)
        let client = fixture.client(router)
        let profile = try #require(try await client.profiles().first)
        await #expect(throws: HAError.offlineLogout) { try await client.forget(profile: profile.id) }
        #expect(try await client.profiles().isEmpty)
        let observed = await router.calls
        #expect(observed == ["home.example.org:/auth/revoke", "remote.example.org:/auth/revoke"])
        await #expect(throws: HAError.reauthorize) { try await client.request(fixture.local, path: "/api/config") }
    }

    @Test func rejectedRefreshIsRemovedAndDoesNotLoop() async throws {
        let fixture = try Fixture()
        let router = OAuthFixtureTransport(rejectRefresh: true)
        let client = fixture.client(router)
        for _ in 0..<2 {
            await #expect(throws: HAError.reauthorize) { try await client.request(fixture.local, path: "/api/config") }
        }
        let observed = await router.calls
        #expect(observed == ["home.example.org:/auth/token"])
        #expect(try await client.profiles().first?.endpoints.first(where: { $0.id == fixture.local.id })?.needsSignIn == true)
    }

    @Test func compactSnapshotAppliesOnlySelectedEntitiesAndFreshReconnect() throws {
        let initial = try json(#"{"a":{"sensor.fixture":{"s":"12","a":{"friendly_name":"Fixture","old":true}},"sensor.unselected":{"s":"off"}}}"#)
        let change = try json(#"{"c":{"sensor.fixture":{"+":{"s":"16","a":{"unit":"min"}},"-":{"a":["old"]}}}}"#)
        let removed = try json(#"{"r":["sensor.fixture"]}"#)
        var states: [String: HAEntity] = [:]
        HAReadAPI.apply(initial, allowed: ["sensor.fixture"], to: &states)
        HAReadAPI.apply(change, allowed: ["sensor.fixture"], to: &states)
        #expect(states["sensor.fixture"]?.state == "16")
        #expect(states["sensor.fixture"]?.title == "Fixture")
        #expect(states["sensor.fixture"]?.attributes["old"] == nil)
        #expect(states["sensor.unselected"] == nil)
        HAReadAPI.apply(removed, allowed: ["sensor.fixture"], to: &states)
        #expect(states.isEmpty)
        HAReadAPI.apply(initial, allowed: ["sensor.fixture"], to: &states)
        #expect(states["sensor.fixture"]?.state == "12")
    }

    @Test func pickupDayPreservesAllDayDatesAndUsesServerTimeZone() throws {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = try #require(TimeZone(identifier: "Europe/Ljubljana"))
        #expect(HAReadAPI.pickupDay("2026-03-29", calendar: calendar) == "2026-03-29")
        #expect(HAReadAPI.pickupDay("2026-03-28T23:10:00.123Z", calendar: calendar) == "2026-03-29")
        #expect(HAReadAPI.pickupDay("2026-10-25T02:10:00+02:00", calendar: calendar) == "2026-10-25")
        #expect(HAReadAPI.pickupDay("2026-10-25T02:10:00+01:00", calendar: calendar) == "2026-10-25")
        #expect(HAReadAPI.pickupDay("2026-02-31", calendar: calendar) == nil)
    }

    private static func metadata(host: String, s256: Bool) -> HAHTTPResponse {
        metadata(authorization: "https://\(host)/auth/authorize", token: "https://\(host)/auth/token", s256: s256)
    }

    private static func metadata(authorization: String, token: String, s256: Bool) -> HAHTTPResponse {
        HAHTTPResponse(status: 200, data: Data("""
        {"authorization_endpoint":"\(authorization)","token_endpoint":"\(token)","code_challenge_methods_supported":["\(s256 ? "S256" : "plain")"]}
        """.utf8))
    }

    private func json(_ text: String) throws -> HAJSON { try JSONDecoder().decode(HAJSON.self, from: Data(text.utf8)) }
}

private struct Fixture {
    let local: HAEndpoint
    let remote: HAEndpoint

    init(useHostedClient: Bool = false) throws {
        let localOrigin = try HAOrigin("https://home.example.org")
        let remoteOrigin = try HAOrigin("https://remote.example.org")
        local = HAEndpoint(id: UUID(), origin: localOrigin, role: .local, needsSignIn: false,
                           oauthClientID: useHostedClient ? nil : localOrigin.oauthClientID)
        remote = HAEndpoint(id: UUID(), origin: remoteOrigin, role: .remote, needsSignIn: false,
                            oauthClientID: useHostedClient ? nil : remoteOrigin.oauthClientID)
    }

    func client(_ router: OAuthFixtureTransport) -> HAClient {
        let profile = HAProfile(id: UUID(), name: "Fixture Home", version: "2026.10.0", timeZone: "Europe/Ljubljana",
                                endpoints: [local, remote], preferredRole: .local)
        let saved = HAStoredProfile(profile: profile, userID: "fixture-user", refreshTokens: [local.id: "fixture-home", remote.id: "fixture-remote"])
        return HAClient(transport: HATransport { try await router.send($0) }, store: HASecureStore(load: { [saved] }, save: { _ in }))
    }
}

private actor OAuthFixtureTransport {
    private(set) var calls: [String] = []
    let apiStatus: Int
    let revokeRemoteStatus: Int
    let rejectRefresh: Bool

    init(apiStatus: Int = 200, revokeRemoteStatus: Int = 200, rejectRefresh: Bool = false) {
        self.apiStatus = apiStatus
        self.revokeRemoteStatus = revokeRemoteStatus
        self.rejectRefresh = rejectRefresh
    }

    func send(_ request: URLRequest) async throws -> HAHTTPResponse {
        guard let url = request.url, let host = url.host else { throw HAError.invalidAddress }
        let suffix = host == "home.example.org" ? "home" : "remote"
        calls.append("\(host):\(url.path)")
        if url.path == "/auth/revoke" {
            let fields = String(decoding: request.httpBody ?? Data(), as: UTF8.self)
            guard fields == "token=fixture-\(suffix)" else { throw HAError.differentInstallation }
            return HAHTTPResponse(status: suffix == "home" ? 200 : revokeRemoteStatus, data: Data())
        }
        if url.path == "/auth/token" {
            let fields = String(decoding: request.httpBody ?? Data(), as: UTF8.self)
            guard fields.contains("refresh_token=fixture-\(suffix)"),
                  fields.contains("client_id=https%3A%2F%2F\(host)%2Fhome_live_activities_ios") else {
                throw HAError.differentInstallation
            }
            try await Task.sleep(for: .milliseconds(50))
            if rejectRefresh { return HAHTTPResponse(status: 400, data: Data(#"{"error":"invalid_grant"}"#.utf8)) }
            return HAHTTPResponse(status: 200, data: Data("""
                {"access_token":"access-\(suffix)","expires_in":1800,"token_type":"Bearer"}
                """.utf8))
        }
        guard request.value(forHTTPHeaderField: "Authorization") == "Bearer access-\(suffix)" else { throw HAError.differentInstallation }
        return HAHTTPResponse(status: apiStatus, data: Data("{}".utf8))
    }
}
