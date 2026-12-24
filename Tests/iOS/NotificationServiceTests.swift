import Foundation
import Testing
import UIKit
import UserNotifications

/// The notification extension, called the way iOS calls it.
@Suite(.serialized)
struct NotificationServiceTests {
    private let home = URL(string: "https://home.example.test:8123")!
    private let away = URL(string: "https://away.example.test")!

    private func configuration(_ answers: [String: FakeWeb.Answer]) -> URLSessionConfiguration {
        FakeWeb.start(answers)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [FakeWeb.self]
        return configuration
    }

    private var png: Data {
        UIGraphicsImageRenderer(size: CGSize(width: 20, height: 10)).pngData { $0.fill(CGRect(x: 0, y: 0, width: 20, height: 10)) }
    }

    @Test func buttonsAreAddedAndTheTextIsKept() async throws {
        let content = UNMutableNotificationContent()
        content.title = "Front door"
        content.body = "Someone is at the door"
        content.userInfo = ["actions": [["id": "UNLOCK", "title": "Unlock"]]]
        let request = UNNotificationRequest(identifier: "test", content: content, trigger: nil)
        let service = NotificationService()
        let result = await withCheckedContinuation { done in
            service.didReceive(request) { content in
                done.resume(returning: [content.title, content.body, content.categoryIdentifier])
            }
        }
        #expect(result[0] == "Front door" && result[1] == "Someone is at the door")
        #expect(result[2] == RichNotification(content.userInfo).categoryID)
        // iOS may say the time is up just as the notification is ready. It must still be shown only once.
        service.serviceExtensionTimeWillExpire()
        #expect(await UNUserNotificationCenter.current().notificationCategories().contains { $0.identifier == result[2] })
    }

    @Test func thePictureComesFromTheFirstAddressThatAnswers() async throws {
        let answers: [String: FakeWeb.Answer] = ["home.example.test": .failure, "away.example.test": .data(200, png)]
        let file = try #require(await NotificationService.download("/api/image?authSig=a", origins: [home, away],
                                                                   configuration: configuration(answers)))
        defer { try? FileManager.default.removeItem(at: file) }
        #expect(file.pathExtension == "jpg" && UIImage(contentsOfFile: file.path) != nil)
        #expect(FakeWeb.requested == ["home.example.test", "away.example.test"])
    }

    @Test func aSignedAddressIsNotHandedToAnotherServer() async {
        let answers: [String: FakeWeb.Answer] = [
            "home.example.test": .redirect(URL(string: "https://evil.example.test/a.png")!), "evil.example.test": .data(200, png)]
        #expect(await NotificationService.download("/a.png", origins: [home], configuration: configuration(answers)) == nil)
        #expect(FakeWeb.requested == ["home.example.test"])
    }

    @Test func aMissingOrBrokenPictureIsLeftOut() async {
        #expect(await NotificationService.download("/a.png", origins: [home],
                                                   configuration: configuration(["home.example.test": .data(404, png)])) == nil)
        #expect(await NotificationService.download("/a.png", origins: [home],
                                                   configuration: configuration(["home.example.test": .data(200, Data("<html>".utf8))])) == nil)
        #expect(await NotificationService.download("/a.png", origins: []) == nil)
    }
}

private final class FakeWeb: URLProtocol, @unchecked Sendable {
    enum Answer: Sendable { case data(Int, Data), redirect(URL), failure }

    private static let lock = NSLock()
    nonisolated(unsafe) private static var answers: [String: Answer] = [:]
    nonisolated(unsafe) private static var hosts: [String] = []
    static var requested: [String] { lock.withLock { hosts } }

    static func start(_ new: [String: Answer]) {
        lock.withLock {
            answers = new
            hosts = []
        }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard let url = request.url, let host = url.host else { return }
        let answer = Self.lock.withLock {
            Self.hosts.append(host)
            return Self.answers[host] ?? .failure
        }
        switch answer {
        case .failure:
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
        case .data(let status, let data):
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!,
                                cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        case .redirect(let target):
            let response = HTTPURLResponse(url: url, statusCode: 302, httpVersion: nil,
                                           headerFields: ["Location": target.absoluteString])!
            client?.urlProtocol(self, wasRedirectedTo: URLRequest(url: target), redirectResponse: response)
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocolDidFinishLoading(self)
        }
    }
}
