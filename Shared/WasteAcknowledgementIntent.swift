import AppIntents
import Foundation

struct WasteAcknowledgementIntent: LiveActivityIntent {
    static var title: LocalizedStringResource { "Bins are out" }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresLocalDeviceAuthentication }
    static var isDiscoverable: Bool { false }

    @Parameter(title: "Activity") var lifecycleID: String
    @Parameter(title: "Bins shown") var kinds: [String]

    init() {}

    init(lifecycleID: UUID, kinds: [WasteKind]) {
        self.lifecycleID = lifecycleID.uuidString
        self.kinds = kinds.map(\.rawValue)
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        #if !WIDGET_EXTENSION
        if let id = UUID(uuidString: lifecycleID) {
            await RemoteActivities.shared.acknowledgeWaste(lifecycleID: id, kinds: kinds)
        }
        #endif
        return .result()
    }
}
