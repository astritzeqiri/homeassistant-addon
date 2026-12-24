import CryptoKit
import Foundation
import ImageIO
import UniformTypeIdentifiers
import UserNotifications

/// The picture and buttons of a notification from Home Assistant. The notification extension adds
/// them before iOS shows it, and the app reads which button was pressed.
struct RichNotification: Equatable, Sendable {
    struct Action: Equatable, Sendable {
        let id: String
        let title: String
        var symbol: String?
        var destructive = false
    }

    static let maximumActions = 4
    static let maximumImageBytes = 10_000_000
    /// Keeps the IDs of Home Assistant's buttons apart from the ones iOS defines.
    private static let prefix = "hla."

    let installation: String?
    let notificationID: String?
    let image: String?
    let actions: [Action]

    init(_ info: [AnyHashable: Any]) {
        installation = info["installation"] as? String
        notificationID = info["notification_id"] as? String
        image = info["image"] as? String
        actions = (info["actions"] as? [[String: Any]] ?? []).prefix(Self.maximumActions).compactMap { item in
            guard let id = item["id"] as? String, let title = item["title"] as? String, !id.isEmpty, !title.isEmpty else { return nil }
            return Action(id: id, title: title, symbol: item["symbol"] as? String,
                          destructive: item["destructive"] as? Bool ?? false)
        }
    }

    /// The Home Assistant button behind a response, or nil for a plain tap or a dismissal.
    static func action(in identifier: String) -> String? {
        identifier.hasPrefix(prefix) ? String(identifier.dropFirst(prefix.count)) : nil
    }

    // MARK: Buttons

    /// iOS shows only buttons of a registered category, so equal sets of buttons share one.
    var categoryID: String? {
        guard !actions.isEmpty else { return nil }
        let text = actions.map { [$0.id, $0.title, $0.symbol ?? "", $0.destructive ? "1" : "0"].joined(separator: "\u{1F}") }
            .joined(separator: "\u{1E}")
        return Self.prefix + SHA256.hash(data: Data(text.utf8)).prefix(12).map { String(format: "%02x", $0) }.joined()
    }

    /// Every button needs an unlocked iPhone, because it can open a door or switch something off.
    var category: UNNotificationCategory? {
        guard let categoryID else { return nil }
        return UNNotificationCategory(identifier: categoryID, actions: actions.map { action in
            UNNotificationAction(identifier: Self.prefix + action.id, title: action.title,
                                 options: action.destructive ? [.authenticationRequired, .destructive] : .authenticationRequired,
                                 icon: action.symbol.map { UNNotificationActionIcon(systemImageName: $0) })
        }, intentIdentifiers: [])
    }

    /// Whether a registered category is one of these, and may go once no shown notification uses it.
    static func isOwn(_ category: String) -> Bool { category.hasPrefix(prefix) }

    // MARK: Picture

    /// Where to load the picture: an https address as it is, or a path on each known address of the
    /// Home Assistant that sent it. The path carries a short-lived signature instead of a login.
    static func addresses(of image: String, origins: [URL]) -> [URL] {
        if !image.hasPrefix("/") {
            guard let url = URL(string: image), url.scheme?.lowercased() == "https", url.host?.isEmpty == false,
                  url.user == nil, url.password == nil else { return [] }
            return [url]
        }
        guard !image.hasPrefix("//"), !image.contains("\\") else { return [] }
        return origins.compactMap { origin in
            guard origin.scheme == "https", let url = URL(string: image, relativeTo: origin)?.absoluteURL,
                  url.scheme == "https", url.host == origin.host, url.port == origin.port, url.user == nil else { return nil }
            return url
        }
    }

    /// Bounded picture data in a format notifications can show, with its file extension.
    /// The extension may use little memory, so anything but a GIF is decoded at screen size.
    static func attachment(_ data: Data) -> (data: Data, type: String)? {
        guard data.count <= maximumImageBytes, let source = CGImageSourceCreateWithData(data as CFData, nil),
              let type = CGImageSourceGetType(source).flatMap({ UTType($0 as String) }) else { return nil }
        if type == .gif { return (data, "gif") }
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: 1200
        ] as CFDictionary) else { return nil }
        let result = NSMutableData()
        guard let target = CGImageDestinationCreateWithData(result, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(target, image, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
        return CGImageDestinationFinalize(target) ? (result as Data, "jpg") : nil
    }

    // MARK: Home Assistant addresses

    /// The verified addresses of each installation, best first. The app writes them and the extension
    /// reads them; the login stays in the app's keychain.
    static func originsFile() -> URL? {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "HAImageAppGroup") as? String, !group.isEmpty else { return nil }
        return FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group)?
            .appendingPathComponent("Library/Application Support/NotificationOrigins.json")
    }

    static func origins(of installation: String?, file: URL?) -> [URL] {
        guard let installation, let file, let data = try? Data(contentsOf: file),
              let saved = try? JSONDecoder().decode([String: [URL]].self, from: data) else { return [] }
        return saved[installation] ?? []
    }

    static func save(_ origins: [String: [URL]], file: URL?) {
        guard let file else { return }
        guard !origins.isEmpty else {
            try? FileManager.default.removeItem(at: file)
            return
        }
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        guard let data = try? encoder.encode(origins), data != (try? Data(contentsOf: file)) else { return }
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        // A notification can arrive while the iPhone is locked.
        try? data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
}
