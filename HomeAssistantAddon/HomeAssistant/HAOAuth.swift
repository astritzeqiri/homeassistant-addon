import CryptoKit
import Foundation
import Security

struct HAOAuthConfiguration: Sendable {
    let clientID: URL
    let callback: URL

    init(clientID: String, callback: String) throws {
        guard let id = URL(string: clientID), let callbackURL = URL(string: callback),
              id.scheme == "https", let clientHost = id.host, !clientHost.isEmpty, id.user == nil, id.password == nil,
              id.query == nil, id.fragment == nil, !id.path.isEmpty, id.path != "/",
              callbackURL.scheme == "https", callbackURL.host == clientHost, (callbackURL.port ?? 443) == 443,
              (id.port ?? 443) == 443, callbackURL.user == nil, callbackURL.password == nil,
              !callbackURL.path.isEmpty, callbackURL.path != "/", callbackURL.query == nil, callbackURL.fragment == nil
        else { throw HAError.setupRequired }
        self.clientID = id
        self.callback = callbackURL
    }

    static func bundled() throws -> Self {
        try Self(clientID: Bundle.main.object(forInfoDictionaryKey: "HAOAuthClientID") as? String ?? "",
                 callback: Bundle.main.object(forInfoDictionaryKey: "HAOAuthCallbackURL") as? String ?? "")
    }
}

struct HAOAuthTransaction: Sendable {
    let origin: HAOrigin
    let configuration: HAOAuthConfiguration
    let authorizationURL: URL
    private let state: String
    private let verifier: String
    private let expiration: Date

    init(origin: HAOrigin, configuration: HAOAuthConfiguration, now: Date = .now) throws {
        self.origin = origin
        self.configuration = configuration
        state = try Self.randomValue()
        verifier = try Self.randomValue()
        expiration = now.addingTimeInterval(600)
        let challenge = Self.base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
        authorizationURL = try origin.resource("/auth/authorize", query: [
            .init(name: "response_type", value: "code"),
            .init(name: "client_id", value: configuration.clientID.absoluteString),
            .init(name: "redirect_uri", value: configuration.callback.absoluteString),
            .init(name: "state", value: state),
            .init(name: "code_challenge", value: challenge),
            .init(name: "code_challenge_method", value: "S256")
        ])
    }

    func exchangeFields(callback url: URL, now: Date = .now) throws -> [String: String] {
        let expected = configuration.callback
        let callbackParts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        let expectedPath = URLComponents(url: expected, resolvingAgainstBaseURL: false)?.percentEncodedPath
        let query = callbackParts?.queryItems ?? []
        let states = query.filter { $0.name == "state" }
        let codes = query.filter { $0.name == "code" }
        guard now < expiration, url.scheme == "https", url.host == expected.host,
              (url.port ?? 443) == (expected.port ?? 443), callbackParts?.percentEncodedPath == expectedPath,
              url.user == nil, url.password == nil, url.fragment == nil,
              states.count == 1, states.first?.value == state else { throw HAError.invalidCallback }
        if query.contains(where: { $0.name == "error" }) { throw HAError.authorizationRejected }
        guard codes.count == 1, let code = codes.first?.value, !code.isEmpty, code.utf8.count <= 4096 else { throw HAError.invalidCallback }
        return ["grant_type": "authorization_code", "client_id": configuration.clientID.absoluteString,
                "code": code, "code_verifier": verifier]
    }

    private static func randomValue() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = bytes.withUnsafeMutableBytes { buffer in
            SecRandomCopyBytes(kSecRandomDefault, buffer.count, buffer.baseAddress!)
        }
        guard status == errSecSuccess else { throw HAError.lockedStorage }
        return base64URL(Data(bytes))
    }

    private static func base64URL(_ bytes: Data) -> String {
        bytes.base64EncodedString().replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
}

struct HATokenResponse: Decodable, Sendable {
    let access_token: String
    let refresh_token: String?
    let expires_in: Double
    let token_type: String

    var valid: Bool { !access_token.isEmpty && expires_in.isFinite && expires_in > 0 && token_type.lowercased() == "bearer" }
}

extension HATransport {
    func prepareOAuth(origin: HAOrigin, configuration: HAOAuthConfiguration) async throws -> HAOAuthTransaction {
        let response = try await response(origin, "/.well-known/oauth-authorization-server")
        guard response.status != 404 else { throw HAError.incompatible }
        let metadata = try decode(HAJSON.self, response)
        guard metadata["code_challenge_methods_supported"]?.array?.contains(.string("S256")) == true else { throw HAError.incompatible }
        for (field, path) in [("authorization_endpoint", "/auth/authorize"), ("token_endpoint", "/auth/token")] {
            guard let value = metadata[field]?.string, let url = URL(string: value), origin.matches(url),
                  url.path == path, url.query == nil, url.fragment == nil else { throw HAError.invalidResponse }
        }
        return try HAOAuthTransaction(origin: origin, configuration: configuration)
    }

    func issueToken(origin: HAOrigin, fields: [String: String], refreshing: Bool) async throws -> HATokenResponse {
        let result = try await response(origin, "/auth/token", form: fields)
        if result.status == 400 || result.status == 401 || result.status == 403 {
            if refreshing {
                let errorCode = (try? JSONDecoder().decode(HAJSON.self, from: result.data))?["error"]?.string
                if result.status != 400 || ["invalid_grant", "access_denied"].contains(errorCode ?? "") {
                    throw HAError.reauthorize
                }
                throw HAError.invalidResponse
            }
            throw HAError.authorizationRejected
        }
        let token = try decode(HATokenResponse.self, result)
        guard token.valid else { throw HAError.invalidResponse }
        return token
    }
}
