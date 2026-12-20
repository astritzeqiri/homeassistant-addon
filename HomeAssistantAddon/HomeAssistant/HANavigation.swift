import Foundation

/// Open configured HA pages in Companion, with the original web URL as a fallback.
/// Companion chooses its own signed-in server, as in the 3D Rooms app.
struct HANavigation: Equatable, Sendable {
    let url: URL
    let fallbackURL: URL?

    init?(link: String?, origins: [HAOrigin]) {
        guard let link, link.count <= 200 else { return nil }
        let destination: URL
        if link.hasPrefix("/"), !link.hasPrefix("//"), let origin = origins.first {
            guard let resolved = URL(string: origin.title + link) else { return nil }
            destination = resolved
        } else {
            guard let resolved = URL(string: link),
                  ["https", "homeassistant"].contains(resolved.scheme?.lowercased() ?? "") else { return nil }
            destination = resolved
        }

        guard origins.contains(where: { $0.matches(destination) }),
              let parts = URLComponents(url: destination, resolvingAgainstBaseURL: false) else {
            url = destination
            fallbackURL = nil
            return
        }
        var companion = URLComponents()
        companion.scheme = "homeassistant"
        companion.host = "navigate"
        companion.percentEncodedPath = parts.percentEncodedPath.isEmpty ? "/" : parts.percentEncodedPath
        companion.percentEncodedQuery = parts.percentEncodedQuery
        companion.percentEncodedFragment = parts.percentEncodedFragment
        guard let companionURL = companion.url else { return nil }
        url = companionURL
        fallbackURL = destination
    }
}
