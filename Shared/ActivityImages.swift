import CryptoKit
import Foundation
import ImageIO
import SwiftUI
import UIKit

/// Local image rendering only. Downloads belong to the authenticated host app.
enum ActivityImages {
    static let builtins = [
        "/local/waste/bio.png": "BinBio", "/local/waste/other-waste.png": "BinResidual",
        "/local/waste/paper.png": "BinPaper", "/local/waste/packaging.png": "BinPackaging"
    ]
    static let maximumFiles = 64

    static func path(_ source: String) -> String? {
        guard !source.isEmpty, source.count <= 512,
              !source.contains(where: { $0.isWhitespace || $0.isNewline || $0.asciiValue.map { $0 < 32 } == true }),
              !source.contains("\\"), !source.contains("%"),
              let parts = URLComponents(string: source), parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil,
              (parts.scheme == nil && parts.host == nil) || (parts.scheme == "https" && parts.host?.isEmpty == false),
              parts.path.hasPrefix("/local/"), !parts.path.split(separator: "/").contains(".."),
              ["png", "jpg", "jpeg", "webp"].contains(URL(fileURLWithPath: parts.path).pathExtension.lowercased()) else { return nil }
        return parts.path
    }

    static func root() -> URL? {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "HAImageAppGroup") as? String,
              !group.isEmpty, let container = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else { return nil }
        return container.appendingPathComponent("Library/Caches/ActivityImages", isDirectory: true)
    }

    static func file(_ source: String, installation: String, root: URL) -> URL {
        let scope = SHA256.hash(data: Data(installation.utf8)).map { String(format: "%02x", $0) }.joined()
        let key = SHA256.hash(data: Data(source.utf8)).map { String(format: "%02x", $0) }.joined()
        return root.appendingPathComponent(scope, isDirectory: true).appendingPathComponent(key + ".png")
    }

    static func image(_ source: String?, installation: String?) -> UIImage? {
        guard let source, let path = path(source) else { return nil }
        if let installation, let root = root(),
           let data = try? Data(contentsOf: file(source, installation: installation, root: root)),
           let cached = UIImage(data: data, scale: 3) { return cached }
        return builtins[path].flatMap { UIImage(named: $0) }
    }

    /// Decode a bounded raster and downsample before the extension ever opens it.
    static func thumbnail(_ data: Data) -> Data? {
        guard data.count <= 2_000_000, let source = CGImageSourceCreateWithData(data as CFData, nil),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int,
              width > 0, height > 0, width <= 4096, height <= 4096,
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 132,
                kCGImageSourceShouldCacheImmediately: true
              ] as CFDictionary) else { return nil }
        return UIImage(cgImage: image, scale: 3, orientation: .up).pngData()
    }

    static func store(_ data: Data, source: String, installation: String, root: URL) throws {
        guard path(source) != nil, let thumbnail = thumbnail(data) else { return }
        let file = file(source, installation: installation, root: root)
        let directory = file.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try thumbnail.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        let files = try FileManager.default.contentsOfDirectory(at: directory,
            includingPropertiesForKeys: [.contentModificationDateKey]).sorted {
            let first = (try? $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
            let second = (try? $1.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
            return first > second
        }
        for old in files.dropFirst(maximumFiles) { try? FileManager.default.removeItem(at: old) }
    }

    static func remove(installation: String) {
        guard let root = root() else { return }
        let directory = file("", installation: installation, root: root).deletingLastPathComponent()
        try? FileManager.default.removeItem(at: directory)
    }
}

private struct ActivityImageInstallationKey: EnvironmentKey {
    static let defaultValue: String? = nil
}

extension EnvironmentValues {
    var activityImageInstallation: String? {
        get { self[ActivityImageInstallationKey.self] }
        set { self[ActivityImageInstallationKey.self] = newValue }
    }
}
