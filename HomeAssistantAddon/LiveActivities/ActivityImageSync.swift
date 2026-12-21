import ActivityKit
import Foundation

/// Prefetches image paths with the existing HA session. Nothing in the widget downloads.
@MainActor
enum ActivityImageSync {
    static func requestPath(_ source: String, origin: HAOrigin) -> String? {
        guard let path = ActivityImages.path(source), let parts = URLComponents(string: source) else { return nil }
        if parts.scheme != nil {
            guard let url = parts.url, origin.matches(url) else { return nil }
        }
        return path
    }

    /// The images this home's activities use. The bundled ones are only a fallback, never requested.
    static func sources(in status: HAJSON) -> Set<String> {
        let images = (status["custom"]?.array ?? []).flatMap { $0["images"]?.array ?? [] }
        return Set(images.compactMap(\.string).filter { ActivityImages.path($0) != nil })
    }

    static func sync(_ status: HAJSON, profile: HAProfile, hub: HAHub) async {
        guard let installation = profile.liveActivityInstallationID, let root = ActivityImages.root() else { return }
        var sources = Self.sources(in: status)
        // A newly rendered template can introduce an image after the last status refresh.
        for activity in Activity<HomeActivity>.activities where activity.attributes.installationID == installation {
            for block in activity.content.state.view.blocks {
                if case .tiles(let tiles) = block {
                    for tile in tiles.items {
                        if let source = tile.image, ActivityImages.path(source) != nil { sources.insert(source) }
                    }
                }
            }
        }
        var changed = false
        for source in sources.sorted().prefix(ActivityImages.maximumFiles) {
            if Task.isCancelled { return }
            let file = ActivityImages.file(source, installation: installation, root: root)
            if let date = try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
               Date.now.timeIntervalSince(date) < 86400 { continue }
            for endpoint in hub.endpoints(for: profile) {
                guard let path = requestPath(source, origin: endpoint.origin) else { continue }
                do {
                    let response = try await hub.client.request(endpoint, path: path)
                    guard response.status == 200 else { continue }
                    try ActivityImages.store(response.data, source: source, installation: installation, root: root)
                    changed = FileManager.default.fileExists(atPath: file.path) || changed
                    break
                } catch is CancellationError { return }
                catch { continue } // Keep the existing image or bundled/symbol fallback while offline.
            }
        }
        if changed {
            for activity in Activity<HomeActivity>.activities where activity.attributes.installationID == installation &&
                (activity.activityState == .active || activity.activityState == .stale) {
                await activity.update(activity.content)
            }
        }
    }
}
