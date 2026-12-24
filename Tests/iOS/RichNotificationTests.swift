import Foundation
import Testing
import UIKit
import UserNotifications
@testable import HomeAssistantAddon

struct RichNotificationTests {
    private let home = URL(string: "https://home.example.test:8123")!
    private let away = URL(string: "https://away.example.test")!

    @Test func readsThePublishedPayload() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("examples/apns/notification-rich.json")
        let root = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        let note = RichNotification(try #require(root["body"] as? [String: Any]))
        #expect(note.installation == String(repeating: "a", count: 32))
        #expect(note.notificationID?.count == 36)
        #expect(note.image?.hasPrefix("/api/camera_proxy/camera.front_door?authSig=") == true)
        #expect(note.actions.map(\.id) == ["UNLOCK_DOOR", "IGNORE"])
        #expect(note.actions.map(\.destructive) == [false, true])
    }

    @Test func buttonsNeedAnUnlockedPhoneAndShareACategory() throws {
        let info: [AnyHashable: Any] = ["actions": [
            ["id": "UNLOCK", "title": "Unlock", "symbol": "lock.open"], ["id": "OFF", "title": "Off", "destructive": true],
            ["title": "No ID"]
        ]]
        let note = RichNotification(info)
        let category = try #require(note.category)
        #expect(category.actions.count == 2)
        #expect(category.actions.allSatisfy { $0.options.contains(.authenticationRequired) && !$0.options.contains(.foreground) })
        #expect(category.actions[1].options.contains(.destructive))
        #expect(RichNotification.action(in: category.actions[0].identifier) == "UNLOCK")
        #expect(RichNotification.action(in: UNNotificationDefaultActionIdentifier) == nil)
        #expect(RichNotification.isOwn(category.identifier))
        #expect(RichNotification(info).categoryID == category.identifier)
        #expect(RichNotification(["actions": [["id": "UNLOCK", "title": "Open"]]]).categoryID != category.identifier)
        #expect(RichNotification([:]).category == nil)
    }

    @Test func picturesLoadOnlyFromTheSendingHomeOrTheirOwnAddress() {
        let path = "/api/camera_proxy/camera.door?authSig=abc.def"
        #expect(RichNotification.addresses(of: path, origins: [home, away]).map(\.absoluteString) == [
            "https://home.example.test:8123" + path, "https://away.example.test" + path])
        #expect(RichNotification.addresses(of: "https://cdn.example.test/a.jpg", origins: [home]).map(\.host) == ["cdn.example.test"])
        for bad in ["//evil.example.test/a.jpg", "http://cdn.example.test/a.jpg", "https://user@cdn.example.test/a.jpg",
                    "/\\evil.example.test/a.jpg", "file:///etc/hosts", ""] {
            #expect(RichNotification.addresses(of: bad, origins: [home]).isEmpty, "\(bad)")
        }
    }

    @Test func picturesAreBoundedAndConverted() throws {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let png = UIGraphicsImageRenderer(size: CGSize(width: 2400, height: 1200), format: format).pngData { context in
            UIColor.red.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 2400, height: 1200))
        }
        let picture = try #require(RichNotification.attachment(png))
        #expect(picture.type == "jpg")
        #expect(try #require(UIImage(data: picture.data)).size == CGSize(width: 1200, height: 600))
        #expect(RichNotification.attachment(Data("<html>".utf8)) == nil)
        #expect(RichNotification.attachment(Data(count: RichNotification.maximumImageBytes + 1)) == nil)
    }

    @Test func addressesAreSharedPerInstallationAndRemoved() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString)/origins.json")
        defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        RichNotification.save(["one": [home, away], "two": [away]], file: file)
        #expect(RichNotification.origins(of: "one", file: file) == [home, away])
        #expect(RichNotification.origins(of: "three", file: file).isEmpty)
        #expect(RichNotification.origins(of: nil, file: file).isEmpty)
        RichNotification.save([:], file: file)
        #expect(!FileManager.default.fileExists(atPath: file.path))
    }

    @MainActor @Test func aFailedPressIsExplained() {
        #expect(RemoteActivities.notificationPressProblem(.object(["status": .string("done")])) == nil)
        #expect(RemoteActivities.notificationPressProblem(.object(["status": .string("closed")])) != nil)
        #expect(RemoteActivities.notificationPressProblem(HAError.unavailable).contains("unreachable"))
        #expect(RemoteActivities.notificationPressProblem(HAError.commandUncertain).contains("did not confirm"))
    }
}
