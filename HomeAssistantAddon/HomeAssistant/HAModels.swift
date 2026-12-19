import Foundation

enum HAError: LocalizedError, Equatable {
    case invalidAddress, incompatible, invalidCallback, authorizationRejected
    case reauthorize, lockedStorage, unavailable, certificate, unexpectedPage, invalidResponse, redirect, forbidden, notFound
    case differentInstallation, proofUnavailable, alreadyConnected, offlineLogout, calendarMapping, integrationUnavailable
    case commandUncertain

    var errorDescription: String? {
        switch self {
        case .invalidAddress: "Enter an HTTPS Home Assistant address, including its port if needed. Use the server address without a path."
        case .incompatible: "This server does not advertise PKCE S256. Use Home Assistant Core 2026.10 or later and check the server address."
        case .invalidCallback: "The sign-in response could not be verified. Start sign-in again."
        case .authorizationRejected: "Home Assistant did not authorize this sign-in. Try signing in again from the server details."
        case .reauthorize: "This Home Assistant session has expired or was revoked. Sign in again."
        case .lockedStorage: "The secure connection store is unavailable. Unlock your iPhone and try again."
        case .unavailable: "Home Assistant is unreachable. Check the address and network connection."
        case .certificate: "The server’s HTTPS certificate could not be verified. Check its hostname, certificate chain, and expiration."
        case .unexpectedPage: "The address returned a web page instead of the Home Assistant API. Check the server address or sign in to your network."
        case .invalidResponse: "The server returned an unexpected Home Assistant response."
        case .redirect: "The server redirected this request. Enter the final HTTPS Home Assistant address."
        case .forbidden: "Your Home Assistant account does not have permission for this request."
        case .notFound: "Home Assistant could not find this entity or endpoint."
        case .differentInstallation: "This address did not prove it belongs to the same Home Assistant installation and account."
        case .proofUnavailable: "Install and enable the Home Live Activities integration on Home Assistant to verify a second address."
        case .alreadyConnected: "This Home Assistant address is already saved."
        case .offlineLogout: "Removed from this iPhone. Home Assistant could not confirm token revocation. Revoke the session in your Home Assistant profile."
        case .calendarMapping: "Choose a calendar or pickup sensor before checking the schedule."
        case .integrationUnavailable: "Install and enable the Home Live Activities integration on Home Assistant to receive remote Live Activities."
        case .commandUncertain: "Home Assistant did not confirm the command."
        }
    }
}

struct HAOrigin: Hashable, Codable, Sendable {
    let url: URL

    init(_ input: String) throws {
        guard var parts = URLComponents(string: input.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme?.lowercased() == "https", let host = parts.host, !host.isEmpty,
              !host.contains("%"), parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.percentEncodedPath.isEmpty || parts.percentEncodedPath == "/",
              parts.port.map({ 1...65535 ~= $0 }) ?? true else { throw HAError.invalidAddress }
        parts.scheme = "https"
        parts.host = host.lowercased()
        parts.path = ""
        if parts.port == 443 { parts.port = nil }
        guard let url = parts.url else { throw HAError.invalidAddress }
        self.url = url
    }

    init(from decoder: Decoder) throws {
        try self.init(decoder.singleValueContainer().decode(String.self))
    }

    func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        try value.encode(url.absoluteString)
    }

    var title: String { url.absoluteString }
    var oauthClientID: String { title + "/home_live_activities_ios" }

    func matches(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "https" && url.user == nil && url.password == nil &&
            url.host?.lowercased() == self.url.host?.lowercased() && (url.port ?? 443) == (self.url.port ?? 443)
    }

    func resource(_ path: String, query: [URLQueryItem] = []) throws -> URL {
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { throw HAError.invalidAddress }
        parts.path = path
        parts.queryItems = query.isEmpty ? nil : query
        guard let destination = parts.url else { throw HAError.invalidAddress }
        return destination
    }

    func socketURL() throws -> URL {
        let destination = try resource("/api/websocket")
        guard var parts = URLComponents(url: destination, resolvingAgainstBaseURL: false) else { throw HAError.invalidAddress }
        parts.scheme = "wss"
        guard let url = parts.url else { throw HAError.invalidAddress }
        return url
    }
}

enum HAAddressRole: String, Codable, CaseIterable, Identifiable, Sendable {
    case local, remote
    var id: Self { self }
    var title: String { self == .local ? "Home network" : "Remote access" }
}

struct HAEndpoint: Codable, Identifiable, Equatable, Sendable {
    let id: UUID
    let origin: HAOrigin
    let role: HAAddressRole
    var needsSignIn: Bool
    var oauthClientID: String?
}

struct HAProfile: Codable, Identifiable, Equatable, Sendable {
    let id: UUID
    var name: String
    var version: String
    var timeZone: String
    var endpoints: [HAEndpoint]
    var preferredRole: HAAddressRole
    var mappings = HAMappings()
    /// This phone's Home Live Activities registration on the installation. Not an HA device ID.
    var liveActivityDeviceID: String?
    var liveActivityInstallationID: String?

    var orderedEndpoints: [HAEndpoint] {
        endpoints.sorted { $0.role == preferredRole && $1.role != preferredRole }
    }
}

struct HAMappings: Codable, Equatable, Sendable {
    enum WasteSource: String, Codable, CaseIterable, Identifiable, Sendable {
        case calendars, aggregateSensor
        var id: Self { self }
        var title: String { self == .calendars ? "Calendars" : "Pickup sensor" }
    }

    var wasteSource = WasteSource.calendars
    var calendars: [WasteKind: String] = [:]
    var pickupSensor: String?
    var pickupsAttribute = "pickups"
    var pickupKeys: [WasteKind: String] = [:]
    var printerDevice: String?
    var printerState: String?
    var printerProgress: String?
    var printerRemaining: String?
    var printerPauseScript: String?
    var printerResumeScript: String?
    var irrigationDevice: String?
    var irrigationState: String?
    var irrigationRemaining: String?
    var irrigationStopScript: String?
    var irrigationExtendScript: String?

    static let eligibleWaste: [WasteKind] = [.bio, .residual, .paper, .packaging]

    var watchedIDs: [String] {
        let waste = wasteSource == .calendars ? Array(calendars.values) : [pickupSensor].compactMap { $0 }
        return Set(waste + [printerState, printerProgress, printerRemaining, irrigationState, irrigationRemaining].compactMap { $0 }).sorted()
    }
}

enum HAJSON: Codable, Equatable, Sendable {
    case object([String: Self]), array([Self]), string(String), number(Double), bool(Bool), null

    init(from decoder: Decoder) throws {
        let value = try decoder.singleValueContainer()
        if value.decodeNil() { self = .null }
        else if let result = try? value.decode(Bool.self) { self = .bool(result) }
        else if let result = try? value.decode(Double.self) { self = .number(result) }
        else if let result = try? value.decode(String.self) { self = .string(result) }
        else if let result = try? value.decode([Self].self) { self = .array(result) }
        else { self = .object(try value.decode([String: Self].self)) }
    }

    func encode(to encoder: Encoder) throws {
        var value = encoder.singleValueContainer()
        switch self {
        case .object(let data): try value.encode(data)
        case .array(let data): try value.encode(data)
        case .string(let data): try value.encode(data)
        case .number(let data): try value.encode(data)
        case .bool(let data): try value.encode(data)
        case .null: try value.encodeNil()
        }
    }

    subscript(key: String) -> Self? { object?[key] }
    var string: String? { if case let .string(value) = self { value } else { nil } }
    var array: [Self]? { if case let .array(value) = self { value } else { nil } }
    var object: [String: Self]? { if case let .object(value) = self { value } else { nil } }
    var bool: Bool? { if case let .bool(value) = self { value } else { nil } }
}

struct HAEntity: Codable, Identifiable, Equatable, Sendable {
    let id: String
    var state: String
    var attributes: [String: HAJSON]

    var domain: String { String(id.prefix(while: { $0 != "." })) }
    var title: String { attributes["friendly_name"]?.string ?? id }

    enum CodingKeys: String, CodingKey {
        case id = "entity_id"
        case state, attributes
    }
}

struct HADevice: Decodable, Identifiable, Sendable {
    let id: String
    let name: String?
    let name_by_user: String?
    let area_id: String?
    var title: String { name_by_user ?? name ?? "Device" }
}

struct HAServerConfig: Decodable, Sendable {
    let location_name: String
    let time_zone: String
    let version: String

    var compatible: Bool {
        let parts = version.split(separator: ".")
        guard parts.count >= 2, let year = Int(parts[0]), let month = Int(parts[1]) else { return false }
        return (year, month) >= (2026, 10)
    }
}
