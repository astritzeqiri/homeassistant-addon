import Foundation
import UserNotifications

/// Adds the picture and buttons Home Assistant sent with a notification. When something is missing or
/// takes too long, the notification is shown without it.
final class NotificationService: UNNotificationServiceExtension {
    private var pending: Pending?

    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        let pending = Pending(request.content, contentHandler)
        self.pending = pending
        let note = RichNotification(request.content.userInfo)
        pending.task = Task {
            if let category = note.category {
                await Self.register(category)
                pending.setCategory(category.identifier)
            }
            let origins = RichNotification.origins(of: note.installation, file: RichNotification.originsFile())
            if let image = note.image, let file = await Self.download(image, origins: origins) {
                pending.attach(file)
            }
            pending.deliver()
        }
    }

    /// iOS calls this shortly before it would show the original notification.
    override func serviceExtensionTimeWillExpire() {
        pending?.task?.cancel()
        pending?.deliver()
    }

    private static func register(_ category: UNNotificationCategory) async {
        let center = UNUserNotificationCenter.current()
        var known = await center.notificationCategories()
        guard !known.contains(where: { $0.identifier == category.identifier }) else { return }
        if known.count > 40 {
            let shown = Set(await center.deliveredNotifications().map(\.request.content.categoryIdentifier))
            known = known.filter { !RichNotification.isOwn($0.identifier) || shown.contains($0.identifier) }
        }
        center.setNotificationCategories(known.union([category]))
        // Registering is asynchronous. Reading the categories back waits until this one is known.
        _ = await center.notificationCategories()
    }

    static func download(_ image: String, origins: [URL], configuration: URLSessionConfiguration = .ephemeral) async -> URL? {
        configuration.timeoutIntervalForRequest = 8
        configuration.timeoutIntervalForResource = 20
        let session = URLSession(configuration: configuration, delegate: SameSite(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        for address in RichNotification.addresses(of: image, origins: origins) {
            guard !Task.isCancelled else { return nil }
            guard let (file, response) = try? await session.download(from: address) else { continue }
            defer { try? FileManager.default.removeItem(at: file) }
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let size = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, size <= RichNotification.maximumImageBytes,
                  let data = try? Data(contentsOf: file), let picture = RichNotification.attachment(data) else { continue }
            let target = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).\(picture.type)")
            guard (try? picture.data.write(to: target)) != nil else { return nil }
            return target
        }
        return nil
    }
}

/// The notification being prepared. Only the first call to ``deliver`` reaches iOS.
private final class Pending: @unchecked Sendable {
    private let lock = NSLock()
    private var content: UNMutableNotificationContent?
    private let original: UNNotificationContent
    private var handler: ((UNNotificationContent) -> Void)?
    var task: Task<Void, Never>?

    init(_ content: UNNotificationContent, _ handler: @escaping (UNNotificationContent) -> Void) {
        original = content
        self.content = content.mutableCopy() as? UNMutableNotificationContent
        self.handler = handler
    }

    func setCategory(_ id: String) { lock.withLock { content?.categoryIdentifier = id } }

    func attach(_ file: URL) {
        guard let attachment = try? UNNotificationAttachment(identifier: "picture", url: file) else { return }
        lock.withLock { content?.attachments = [attachment] }
    }

    func deliver() {
        let (send, result) = lock.withLock {
            defer { handler = nil }
            return (handler, content ?? original)
        }
        send?(result)
    }
}

/// A signed picture address must not be handed on to another server.
private final class SameSite: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? {
        guard request.url?.scheme == "https", request.url?.host == task.originalRequest?.url?.host,
              request.url?.port == task.originalRequest?.url?.port else { return nil }
        return request
    }
}
