import Foundation

struct HACatalog: Sendable {
    var entities: [HAEntity] = []
    var devices: [HADevice] = []
    var entityDevices: [String: String] = [:]
    var areas: [String: String] = [:]
}

struct HAPickup: Identifiable, Hashable, Sendable {
    let kind: WasteKind
    let day: String
    var id: String { "\(kind.rawValue):\(day)" }
}

struct HAReadAPI: Sendable {
    let client: HAClient
    let configuration: HAOAuthConfiguration

    func catalog(at endpoint: HAEndpoint) async throws -> HACatalog {
        let response = try await client.request(endpoint, configuration: configuration, path: "/api/states")
        let states = try client.transport.decode([HAEntity].self, response)
        let socket = try await client.socket(endpoint, configuration: configuration)
        defer { socket.close() }

        // The unfiltered display command works on 2026.10 and later.
        let registry = try? await socket.command("config/entity_registry/list_for_display", id: 1)
        let ids = Set(states.map(\.id))
        var entityDevices: [String: String] = [:]
        for item in registry?["entities"]?.array ?? [] {
            if let id = item["ei"]?.string, ids.contains(id), let device = item["di"]?.string {
                entityDevices[id] = device
            }
        }
        let deviceIDs = Set(entityDevices.values)
        let deviceData = try? await socket.command("config/device_registry/list", id: 2)
        let devices = ((try? decodeValue([HADevice].self, deviceData)) ?? []).filter { deviceIDs.contains($0.id) }
        let areaIDs = Set(devices.compactMap(\.area_id))
        let areaData = try? await socket.command("config/area_registry/list", id: 3)
        var areas: [String: String] = [:]
        for item in areaData?.array ?? [] {
            if let id = item["area_id"]?.string, let name = item["name"]?.string, areaIDs.contains(id) { areas[id] = name }
        }
        try Task.checkCancellation()
        return HACatalog(entities: states.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending },
                         devices: devices.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending },
                         entityDevices: entityDevices, areas: areas)
    }

    func state(_ id: String, at endpoint: HAEndpoint) async throws -> HAEntity {
        guard id.range(of: #"^[a-z0-9_]+\.[a-z0-9_]+$"#, options: .regularExpression) != nil else { throw HAError.notFound }
        let response = try await client.request(endpoint, configuration: configuration, path: "/api/states/\(id)")
        return try client.transport.decode(HAEntity.self, response)
    }

    func follow(_ ids: [String], at endpoint: HAEndpoint,
                onHealth: @Sendable () async -> Void,
                onStates: @Sendable ([String: HAEntity]) async -> Void) async throws {
        let socket = try await client.socket(endpoint, configuration: configuration)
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

    func pickups(for profile: HAProfile, at endpoint: HAEndpoint, now: Date = .now) async throws -> [HAPickup] {
        guard let zone = TimeZone(identifier: profile.timeZone) else { throw HAError.invalidResponse }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        let mapping = profile.mappings
        let today = calendar.startOfDay(for: now)
        let todayKey = Self.dayKey(today, calendar: calendar)
        var results = Set<HAPickup>()

        switch mapping.wasteSource {
        case .aggregateSensor:
            guard let sensor = mapping.pickupSensor else { throw HAError.calendarMapping }
            let state = try await state(sensor, at: endpoint)
            guard let pickups = state.attributes[mapping.pickupsAttribute]?.object else { throw HAError.invalidResponse }
            for kind in HAMappings.eligibleWaste {
                let key = mapping.pickupKeys[kind] ?? kind.rawValue
                if let value = pickups[key]?.string, let day = Self.pickupDay(value, calendar: calendar), day >= todayKey {
                    results.insert(HAPickup(kind: kind, day: day))
                }
            }
        case .calendars:
            let selected = mapping.calendars.filter { HAMappings.eligibleWaste.contains($0.key) }
            let ids = Set(selected.values)
            guard !ids.isEmpty, let end = calendar.date(byAdding: .day, value: 31, to: today) else { throw HAError.calendarMapping }
            let dateFormatter = ISO8601DateFormatter()
            dateFormatter.timeZone = zone
            let request: HAJSON = .object([
                "entity_id": .array(ids.sorted().map(HAJSON.string)),
                "start_date_time": .string(dateFormatter.string(from: today)),
                "end_date_time": .string(dateFormatter.string(from: end))
            ])
            let raw = try await client.request(endpoint, configuration: configuration, path: "/api/services/calendar/get_events",
                                               query: [.init(name: "return_response", value: nil)], json: request)
            let response = try client.transport.decode(HAJSON.self, raw)
            guard let calendars = response["service_response"]?.object else { throw HAError.invalidResponse }
            for (kind, id) in selected {
                guard let events = calendars[id]?["events"]?.array else { throw HAError.invalidResponse }
                for event in events {
                    if let start = event["start"]?.string, let day = Self.pickupDay(start, calendar: calendar), day >= todayKey {
                        results.insert(HAPickup(kind: kind, day: day))
                    }
                }
            }
        }

        return results.sorted { ($0.day, $0.kind.rawValue) < ($1.day, $1.kind.rawValue) }
    }

    static func pickupDay(_ input: String, calendar: Calendar) -> String? {
        if input.range(of: #"^\d{4}-\d{2}-\d{2}$"#, options: .regularExpression) != nil {
            let values = input.split(separator: "-").compactMap { Int($0) }
            guard values.count == 3, let date = calendar.date(from: DateComponents(year: values[0], month: values[1], day: values[2])),
                  dayKey(date, calendar: calendar) == input else { return nil }
            return input
        }
        let formatter = ISO8601DateFormatter()
        var parsed = formatter.date(from: input)
        if parsed == nil {
            formatter.formatOptions.insert(.withFractionalSeconds)
            parsed = formatter.date(from: input)
        }
        return parsed.map { dayKey($0, calendar: calendar) }
    }

    private static func dayKey(_ date: Date, calendar: Calendar) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", parts.year ?? 0, parts.month ?? 0, parts.day ?? 0)
    }

    private func decodeValue<T: Decodable>(_ type: T.Type, _ json: HAJSON?) throws -> T {
        guard let json else { throw HAError.invalidResponse }
        return try JSONDecoder().decode(type, from: JSONEncoder().encode(json))
    }
}
