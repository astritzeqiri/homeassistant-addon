import Foundation

/// Open configured HA pages in Companion, with the original web URL as a fallback.
/// Select the sending home's name in Companion unless the link already selects a server.
struct HANavigation: Equatable, Sendable {
    let url: URL
    let fallbackURL: URL?

    init?(link: String?, origins: [HAOrigin], serverName: String? = nil) {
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
        if !(parts.queryItems ?? []).contains(where: { $0.name == "server" }),
           let serverName, !serverName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            var selection = URLComponents()
            selection.queryItems = [URLQueryItem(name: "server", value: serverName)]
            if let query = selection.percentEncodedQuery {
                companion.percentEncodedQuery = [parts.percentEncodedQuery, query]
                    .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "&")
            }
        }
        guard let companionURL = companion.url else { return nil }
        url = companionURL
        fallbackURL = destination
    }
}
