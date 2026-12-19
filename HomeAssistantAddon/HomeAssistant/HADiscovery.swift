import Foundation
import Network
import Observation

@MainActor
@Observable
final class HADiscovery {
    struct Suggestion: Identifiable, Hashable, Sendable {
        let name: String
        let origin: HAOrigin
        let role: HAAddressRole
        var id: HAOrigin { origin }
    }

    private var browser: NWBrowser?
    private var timeout: Task<Void, Never>?
    private var generation = UUID()
    private(set) var suggestions: [Suggestion] = []
    private(set) var isSearching = false
    private(set) var message: String?

    func start() {
        stop()
        suggestions = []
        message = nil
        isSearching = true
        let search = generation
        let browser = NWBrowser(for: .bonjourWithTXTRecord(type: "_home-assistant._tcp", domain: "local."), using: .tcp)
        self.browser = browser
        browser.browseResultsChangedHandler = { [weak self] results, _ in
            let candidates = Self.addresses(from: results)
            Task { @MainActor [weak self] in
                guard let self, self.generation == search else { return }
                self.suggestions = candidates
            }
        }
        browser.stateUpdateHandler = { [weak self] state in
            switch state {
            case .failed, .waiting:
                Task { @MainActor [weak self] in
                    guard let self, self.generation == search else { return }
                    self.message = "Search is unavailable. Check Local Network access or enter the HTTPS address manually."
                }
            case .ready:
                Task { @MainActor [weak self] in
                    guard let self, self.generation == search else { return }
                    self.message = nil
                }
            default: break
            }
        }
        browser.start(queue: .main)
        timeout = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(15)) } catch { return }
            guard let self, self.generation == search else { return }
            self.stop()
            if self.suggestions.isEmpty && self.message == nil {
                self.message = "No HTTPS addresses were advertised. Enter the server address manually."
            }
        }
    }

    func stop() {
        generation = UUID()
        browser?.cancel()
        browser = nil
        timeout?.cancel()
        timeout = nil
        isSearching = false
    }

    private nonisolated static func addresses(from results: Set<NWBrowser.Result>) -> [Suggestion] {
        var byOrigin: [HAOrigin: Suggestion] = [:]
        for result in results {
            guard case .bonjour(let record) = result.metadata else { continue }
            let values = record.dictionary
            if values["landingpage"] != nil { continue }
            let name = values["location_name"] ?? "Home Assistant"
            for (key, role) in [("internal_url", HAAddressRole.local), ("external_url", .remote)] {
                if let value = values[key], let origin = try? HAOrigin(value), byOrigin[origin] == nil {
                    byOrigin[origin] = Suggestion(name: name, origin: origin, role: role)
                }
            }
        }
        return byOrigin.values.sorted { ($0.name, $0.origin.title) < ($1.name, $1.origin.title) }
    }
}
