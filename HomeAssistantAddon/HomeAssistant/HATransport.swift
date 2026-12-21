import Foundation

private final class HARejectRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct HAHTTPResponse: Sendable {
    let status: Int
    let data: Data
}

struct HATransport: Sendable {
    private let session: URLSession
    private let performRequest: @Sendable (URLRequest) async throws -> HAHTTPResponse
    private let openSocket: (@Sendable (HAOrigin, String) async throws -> HASocket)?

    init(perform: (@Sendable (URLRequest) async throws -> HAHTTPResponse)? = nil,
         socket: (@Sendable (HAOrigin, String) async throws -> HASocket)? = nil) {
        openSocket = socket
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        configuration.timeoutIntervalForRequest = 12
        configuration.timeoutIntervalForResource = 20
        let session = URLSession(configuration: configuration, delegate: HARejectRedirects(), delegateQueue: nil)
        self.session = session
        performRequest = perform ?? { request in
            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse else { throw HAError.invalidResponse }
            guard http.url == request.url else { throw HAError.redirect }
            return HAHTTPResponse(status: http.statusCode, data: data)
        }
    }

    func response(_ origin: HAOrigin, _ path: String, query: [URLQueryItem] = [], token: String? = nil,
                  form: [String: String]? = nil, json: HAJSON? = nil) async throws -> HAHTTPResponse {
        let url = try origin.resource(path, query: query)
        var request = URLRequest(url: url)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let form {
            request.httpMethod = "POST"
            request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
            request.httpBody = Data(Self.formEncoded(form).utf8)
        } else if let json {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONEncoder().encode(json)
        }

        do {
            let result = try await performRequest(request)
            try Task.checkCancellation()
            guard !(300..<400).contains(result.status) else { throw HAError.redirect }
            guard result.data.count <= 16_000_000 else { throw HAError.invalidResponse }
            return result
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as HAError {
            throw error
        } catch {
            try Task.checkCancellation()
            throw Self.connectionError(error)
        }
    }

    func decode<T: Decodable>(_ type: T.Type, _ response: HAHTTPResponse) throws -> T {
        switch response.status {
        case 200..<300:
            guard let result = try? JSONDecoder().decode(type, from: response.data) else {
                let prefix = String(decoding: response.data.prefix(128), as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                throw prefix.hasPrefix("<!doctype html") || prefix.hasPrefix("<html") ? HAError.unexpectedPage : HAError.invalidResponse
            }
            return result
        case 401: throw HAError.reauthorize
        case 403: throw HAError.forbidden
        case 404: throw HAError.notFound
        case 500..<600: throw HAError.unavailable
        default: throw HAError.invalidResponse
        }
    }

    func socket(origin: HAOrigin, token: String) async throws -> HASocket {
        if let openSocket { return try await openSocket(origin, token) }
        let destination = try origin.socketURL()
        let task = session.webSocketTask(with: destination)
        task.maximumMessageSize = 12_000_000
        let socket = HASocket(channel: HAWebSocketChannel(task: task))
        task.resume()
        do {
            guard try await socket.receive()["type"]?.string == "auth_required" else { throw HAError.invalidResponse }
            guard Self.isSameSocket(task.currentRequest?.url, destination) else { throw HAError.redirect }
            try await socket.send(["type": .string("auth"), "access_token": .string(token)])
            switch try await socket.receive()["type"]?.string {
            case "auth_ok": return socket
            case "auth_invalid": throw HAError.reauthorize
            default: throw HAError.invalidResponse
            }
        } catch {
            socket.close()
            throw error
        }
    }

    /// URLSession reports a WebSocket task's request with the `wss` scheme rewritten to `https`,
    /// so compare everything else. Any other difference means the handshake left the origin.
    static func isSameSocket(_ url: URL?, _ destination: URL) -> Bool {
        guard let url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        if parts.scheme?.lowercased() == "https" { parts.scheme = "wss" }
        return parts.url == destination
    }

    private static func formEncoded(_ fields: [String: String]) -> String {
        let unreserved = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")
        return fields.sorted(by: { $0.key < $1.key }).map { key, value in
            let encodedKey = key.addingPercentEncoding(withAllowedCharacters: unreserved) ?? ""
            let encodedValue = value.addingPercentEncoding(withAllowedCharacters: unreserved) ?? ""
            return "\(encodedKey)=\(encodedValue)"
        }.joined(separator: "&")
    }

    static func connectionError(_ error: Error) -> HAError {
        switch (error as? URLError)?.code {
        case .serverCertificateUntrusted, .serverCertificateHasUnknownRoot, .serverCertificateHasBadDate,
             .serverCertificateNotYetValid, .secureConnectionFailed, .clientCertificateRejected, .clientCertificateRequired:
            .certificate
        default: .unavailable
        }
    }
}

/// The frames under a ``HASocket``, so tests can stand in for the network.
protocol HASocketChannel: Sendable {
    func send(_ text: String) async throws
    func receive() async throws -> Data
    func close()
}

private struct HAWebSocketChannel: HASocketChannel {
    let task: URLSessionWebSocketTask

    func send(_ text: String) async throws { try await task.send(.string(text)) }

    func receive() async throws -> Data {
        switch try await task.receive() {
        case .data(let bytes): return bytes
        case .string(let text): return Data(text.utf8)
        @unknown default: throw HAError.invalidResponse
        }
    }

    func close() { task.cancel(with: .goingAway, reason: nil) }
}

struct HASocket: Sendable {
    let channel: any HASocketChannel

    func close() { channel.close() }

    func send(_ fields: [String: HAJSON]) async throws {
        let text = String(decoding: try JSONEncoder().encode(fields), as: UTF8.self)
        do { try await channel.send(text) }
        catch { try Task.checkCancellation(); throw HATransport.connectionError(error) }
    }

    func receive(timeout: Duration = .seconds(15)) async throws -> HAJSON {
        let watchdog = Task {
            try await Task.sleep(for: timeout)
            close()
        }
        defer { watchdog.cancel() }

        return try await withTaskCancellationHandler {
            let data: Data
            do { data = try await channel.receive() }
            catch let error as HAError { throw error }
            catch { try Task.checkCancellation(); throw HATransport.connectionError(error) }
            guard let json = try? JSONDecoder().decode(HAJSON.self, from: data) else { throw HAError.invalidResponse }
            return json
        } onCancel: { close() }
    }

    func command(_ type: String, id: Int, fields: [String: HAJSON] = [:]) async throws -> HAJSON {
        var message = fields
        message["id"] = .number(Double(id))
        message["type"] = .string(type)
        try await send(message)
        let response = try await receive()
        guard response["id"] == .number(Double(id)), response["type"]?.string == "result" else { throw HAError.invalidResponse }
        guard response["success"]?.bool == true else {
            switch response["error"]?["code"]?.string {
            case "unknown_command": throw HAError.proofUnavailable
            case "unauthorized", "not_allowed": throw HAError.forbidden
            case "not_found": throw HAError.notFound
            default: throw HAError.invalidResponse
            }
        }
        return response["result"] ?? .null
    }
}
