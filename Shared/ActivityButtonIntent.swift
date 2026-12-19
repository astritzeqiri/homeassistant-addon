import AppIntents
import Foundation

/// A tap on a button that Home Assistant put in an activity.
///
/// The app does not know what the button does. A remote activity's press goes to
/// the Home Assistant that started it, which runs the action defined for the
/// button and pushes the new state. The demo moves to its next sample.
struct ActivityButtonIntent: LiveActivityIntent {
    static var title: LocalizedStringResource { "Activity button" }
    static var authenticationPolicy: IntentAuthenticationPolicy { .requiresLocalDeviceAuthentication }
    static var isDiscoverable: Bool { false }

    @Parameter(title: "Activity") var lifecycleID: String
    @Parameter(title: "Button") var buttonID: String

    init() {}

    init(lifecycleID: UUID, buttonID: String) {
        self.lifecycleID = lifecycleID.uuidString
        self.buttonID = buttonID
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        #if !WIDGET_EXTENSION
        if let id = UUID(uuidString: lifecycleID) {
            if DemoActivities.shared.owns(id) {
                await DemoActivities.shared.press(buttonID, for: id)
            } else {
                await RemoteActivities.shared.press(lifecycleID: id, buttonID: buttonID)
            }
        }
        #endif
        return .result()
    }
}
