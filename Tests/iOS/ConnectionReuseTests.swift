import Foundation
import Testing
@testable import HomeAssistantAddon

/// One connection per sync, the last working address first, and one registration per new phone.
@MainActor
struct ConnectionReuseTests {
    @Test func commandsShareOneConnectionAndCountTheirIDs() async throws {
        let server = FixtureServer()
        let hub = try await server.hub()
        let profile = try #require(hub.profiles.first)
        for _ in 0..<3 { _ = try await hub.command(profile, "fixture") }
        await #expect(throws: HAError.notFound) { try await hub.command(profile, "missing") }
        _ = try await hub.command(profile, "fixture")
        #expect(await server.opened == ["home.example.org"])
        #expect(await server.ids == [1, 2, 3, 4, 5])
    }

    @Test func overlappingCommandsDoNotWaitForEachOther() async throws {
        let server = FixtureServer()
        let hub = try await server.hub()
        let profile = try #require(hub.profiles.first)
        _ = try await hub.command(profile, "fixture")
        let slow = Task { try await hub.command(profile, "slow") }
        while await server.types.last != "slow" { await Task.yield() }
        _ = try await hub.command(profile, "press", mayChangeState: true)
        #expect(await server.types == ["fixture", "slow", "press"])
        #expect(await server.opened.count == 2)
        await server.finishSlow()
        _ = try await slow.value
    }

    @Test func aDroppedConnectionIsReplacedOnlyForRepeatableCommands() async throws {
        let server = FixtureServer()
        let hub = try await server.hub()
        let profile = try #require(hub.profiles.first)
        _ = try await hub.command(profile, "fixture")
        await server.drop()
        _ = try await hub.command(profile, "fixture")
        #expect(await server.opened.count == 2)
        // A press never travels on a kept connection, and a lost answer stays uncertain.
        await #expect(throws: HAError.commandUncertain) { try await hub.command(profile, "lost", mayChangeState: true) }
        #expect(await server.types.filter { $0 == "lost" }.count == 1)
        #expect(await server.opened.count == 3)
    }

    @Test func theLastWorkingAddressIsTriedFirst() async throws {
        let server = FixtureServer(offline: ["home.example.org"])
        let hub = try await server.hub()
        let profile = try #require(hub.profiles.first)
        _ = try await hub.command(profile, "fixture")
        _ = try await hub.command(profile, "press", mayChangeState: true)
        #expect(await server.opened == ["home.example.org", "remote.example.org", "remote.example.org"])
        #expect(hub.endpoints(for: profile).map(\.role) == [.remote, .local])
        // When it stops working the other one is used again.
        await server.setOffline(["remote.example.org"])
        _ = try await hub.command(profile, "press", mayChangeState: true)
        #expect(await server.opened.suffix(2) == ["remote.example.org", "home.example.org"])
        #expect(hub.endpoints(for: profile).map(\.role) == [.local, .remote])
    }

    @Test func choosingAPreferredAddressForgetsTheLastWorkingOne() async throws {
        let server = FixtureServer(offline: ["home.example.org"])
        let hub = try await server.hub()
        let profile = try #require(hub.profiles.first)
        _ = try await hub.command(profile, "fixture")
        try await hub.update(profile.id, role: .local)
        #expect(hub.endpoints(for: try #require(hub.profiles.first)).map(\.role) == [.local, .remote])
    }

    @Test func overlappingSyncsRunOnceOnOneConnection() async throws {
        let server = FixtureServer()
        let hub = try await server.hub(device: "device")
        let remote = RemoteActivities(hub: hub)
        async let launch: Void = remote.reconcile()
        async let foreground: Void = remote.reconcile()
        _ = await (launch, foreground)
        let types = await server.types
        #expect(types.filter { $0.hasSuffix("device/register") }.count == 1)
        #expect(types.filter { $0.hasSuffix("device/status") }.count == 1)
        #expect(await server.opened.count == 1)
    }

    @Test func aNewPhoneIsRegisteredOnce() async throws {
        let server = FixtureServer()
        let hub = try await server.hub()
        let remote = RemoteActivities(hub: hub)
        let profile = try #require(hub.profiles.first)
        async let automatic: Void = remote.register(profile)
        async let button: Void = remote.register(profile)
        _ = try await (automatic, button)
        #expect(await server.types.filter { $0.hasSuffix("device/register") }.count == 1)
        #expect(hub.profiles.first?.liveActivityDeviceID == "device")
        #expect(remote.failures.isEmpty)
    }
}

/// Answers integration commands without a network. ``slow`` waits and ``lost`` drops the connection.
private actor FixtureServer {
    private(set) var opened: [String] = []
    private(set) var types: [String] = []
    private(set) var ids: [Int] = []
    private var offline: Set<String>
    private var generation = 0
    private var slow: CheckedContinuation<Void, Never>?

    init(offline: Set<String> = []) { self.offline = offline }

    func setOffline(_ hosts: Set<String>) { offline = hosts }
    func drop() { generation += 1 }
    func finishSlow() { slow?.resume(); slow = nil }

    private func open(_ host: String) throws -> Int {
        opened.append(host)
        if offline.contains(host) { throw HAError.unavailable }
        return generation
    }

    fileprivate func answer(_ text: String, generation: Int) async throws -> Data {
        guard generation == self.generation else { throw HAError.unavailable }
        let message = try JSONDecoder().decode(HAJSON.self, from: Data(text.utf8))
        guard let type = message["type"]?.string, case .number(let id)? = message["id"] else { throw HAError.invalidResponse }
        types.append(type)
        ids.append(Int(id))
        if type == "slow" { await withCheckedContinuation { slow = $0 } }
        if type == "lost" { throw HAError.unavailable }
        var reply: [String: HAJSON] = ["id": .number(id), "type": .string("result"), "success": .bool(type != "missing")]
        if type == "missing" { reply["error"] = .object(["code": .string("not_found")]) }
        reply["result"] = .object(["device_id": .string("device"), "installation_id": .string("installation"),
                                   "environment": .string("development")])
        return try JSONEncoder().encode(HAJSON.object(reply))
    }

    @MainActor func hub(device: String? = nil) async throws -> HAHub {
        let origins = [try HAOrigin("https://home.example.org"), try HAOrigin("https://remote.example.org")]
        let endpoints = zip(origins, [HAAddressRole.local, .remote]).map { origin, role in
            HAEndpoint(id: UUID(), origin: origin, role: role, needsSignIn: false, oauthClientID: origin.oauthClientID)
        }
        let profile = HAProfile(id: UUID(), name: "Fixture Home", version: "2026.10.0", timeZone: "Europe/Ljubljana",
                                endpoints: endpoints, preferredRole: .local, liveActivityDeviceID: device,
                                liveActivityInstallationID: device == nil ? nil : "installation")
        let saved = HAStoredProfile(profile: profile, userID: "fixture-user",
                                    refreshTokens: Dictionary(uniqueKeysWithValues: endpoints.map { ($0.id, "fixture") }))
        let transport = HATransport { _ in
            HAHTTPResponse(status: 200, data: Data(#"{"access_token":"fixture","expires_in":1800,"token_type":"Bearer"}"#.utf8))
        } socket: { origin, _ in
            HASocket(channel: FixtureChannel(server: self, generation: try await self.open(origin.url.host ?? "")))
        }
        let hub = HAHub(client: HAClient(transport: transport, store: HASecureStore(load: { [saved] }, save: { _ in })))
        await hub.reload()
        return hub
    }
}

private actor FixtureChannel: HASocketChannel {
    let server: FixtureServer
    let generation: Int
    private var sent: String?

    init(server: FixtureServer, generation: Int) {
        self.server = server
        self.generation = generation
    }

    func send(_ text: String) async throws { sent = text }

    func receive() async throws -> Data {
        guard let text = sent else { throw HAError.unavailable }
        sent = nil
        return try await server.answer(text, generation: generation)
    }

    nonisolated func close() {}
}
