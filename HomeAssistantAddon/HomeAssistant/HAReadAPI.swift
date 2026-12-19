import Foundation

struct HAReadAPI: Sendable {
    let client: HAClient

    func state(_ id: String, at endpoint: HAEndpoint) async throws -> HAEntity {
        guard id.range(of: #"^[a-z0-9_]+\.[a-z0-9_]+$"#, options: .regularExpression) != nil else { throw HAError.notFound }
        let response = try await client.request(endpoint, path: "/api/states/\(id)")
        return try client.transport.decode(HAEntity.self, response)
    }

    func follow(_ ids: [String], at endpoint: HAEndpoint,
                onHealth: @Sendable () async -> Void,
                onStates: @Sendable ([String: HAEntity]) async -> Void) async throws {
        let socket = try await client.socket(endpoint)
        defer { socket.close() }
        let subscriptionID = HAJSON.number(1)
        if !ids.isEmpty {
            _ = try await socket.command("subscribe_entities", id: 1, fields: ["entity_ids": .array(ids.map(HAJSON.string))])
        }
        await onHealth()

        let heartbeat = Task {
            do {
                while !Task.isCancelled {
                    try await Task.sleep(for: .seconds(25))
                    try await socket.send(["id": .number(2), "type": .string("ping")])
                }
            } catch { socket.close() }
        }
        defer { heartbeat.cancel() }

        var snapshot: [String: HAEntity] = [:]
        let selected = Set(ids)
        while !Task.isCancelled {
            let frame = try await socket.receive(timeout: .seconds(65))
            guard !ids.isEmpty, frame["id"] == subscriptionID, frame["type"]?.string == "event", let event = frame["event"] else { continue }
            Self.apply(event, allowed: selected, to: &snapshot)
            await onStates(snapshot)
        }
    }

    static func apply(_ event: HAJSON, allowed: Set<String>, to states: inout [String: HAEntity]) {
        for (id, value) in event["a"]?.object ?? [:] where allowed.contains(id) {
            if let state = value["s"]?.string { states[id] = HAEntity(id: id, state: state, attributes: value["a"]?.object ?? [:]) }
        }
        for (id, value) in event["c"]?.object ?? [:] where allowed.contains(id) {
            guard var item = states[id] else { continue }
            let additions = value["+"]
            if let state = additions?["s"]?.string { item.state = state }
            for (key, attr) in additions?["a"]?.object ?? [:] { item.attributes[key] = attr }
            for attr in value["-"]?["a"]?.array ?? [] {
                if let key = attr.string { item.attributes.removeValue(forKey: key) }
            }
            states[id] = item
        }
        for item in event["r"]?.array ?? [] {
            if let id = item.string { states.removeValue(forKey: id) }
        }
    }
}
