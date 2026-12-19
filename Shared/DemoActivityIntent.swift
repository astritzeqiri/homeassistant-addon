import AppIntents
import Foundation

enum DemoAction: String, AppEnum, Sendable {
    case markOut, pausePrint, resumePrint, stopWatering, extendWatering

    static var typeDisplayRepresentation: TypeDisplayRepresentation { "Demo action" }

    static var caseDisplayRepresentations: [Self: DisplayRepresentation] {
        [
            .markOut: "Bins are out",
            .pausePrint: "Pause",
            .resumePrint: "Resume",
            .stopWatering: "Stop",
            .extendWatering: "Add 5 min"
        ]
    }

    var title: LocalizedStringResource {
        switch self {
        case .markOut: "Bins are out"
        case .pausePrint: "Pause"
        case .resumePrint: "Resume"
        case .stopWatering: "Stop"
        case .extendWatering: "Add 5 min"
        }
    }
}

struct DemoActivityIntent: LiveActivityIntent {
    static var title: LocalizedStringResource { "Update offline demo" }

    @Parameter(title: "Activity") var lifecycleID: String
    @Parameter(title: "Demo action") var action: DemoAction

    init() {}

    init(lifecycleID: UUID, action: DemoAction) {
        self.lifecycleID = lifecycleID.uuidString
        self.action = action
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        #if !WIDGET_EXTENSION
        if let id = UUID(uuidString: lifecycleID) {
            await DemoActivities.shared.perform(action, for: id)
        }
        #endif
        return .result()
    }
}
