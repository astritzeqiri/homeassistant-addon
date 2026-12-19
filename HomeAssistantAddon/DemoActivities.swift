import ActivityKit
import Foundation
import Observation

@MainActor
@Observable
final class DemoActivities {
    static let shared = DemoActivities()

    struct Session: Identifiable {
        let id: String
        let lifecycleID: UUID
        var step: DemoSample.Step
    }

    private(set) var sessions: [DemoSample: Session] = [:]
    private(set) var busy: Set<DemoSample> = []
    private(set) var feedback: [DemoSample: String] = [:]
    private(set) var enabled = ActivityAuthorizationInfo().areActivitiesEnabled

    private init() {
        refresh()
    }

    func refresh() {
        enabled = ActivityAuthorizationInfo().areActivitiesEnabled
        var current: [DemoSample: Session] = [:]
        for activity in Activity<HomeActivity>.activities where isActiveDemo(activity) {
            guard let sample = DemoSample(rawValue: activity.attributes.template) else { continue }
            let step = sessions[sample].flatMap { $0.id == activity.id ? $0.step : nil } ?? DemoSample.Step()
            current[sample] = Session(id: activity.id, lifecycleID: activity.attributes.lifecycleID, step: step)
        }
        sessions = current
    }

    func owns(_ lifecycleID: UUID) -> Bool {
        Activity<HomeActivity>.activities.contains { $0.attributes.isDemo && $0.attributes.lifecycleID == lifecycleID }
    }

    func observeAuthorization() async {
        for await permission in ActivityAuthorizationInfo().activityEnablementUpdates {
            enabled = permission
            refresh()
        }
    }

    func observe(_ id: String) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.id == id }) else {
            refresh()
            return
        }
        for await state in activity.activityStateUpdates where !isCurrent(state) {
            refresh()
            break
        }
    }

    func start(_ sample: DemoSample) {
        refresh()
        guard enabled, sessions[sample] == nil, !busy.contains(sample) else { return }
        do {
            let attributes = HomeActivity(lifecycleID: UUID(), template: sample.rawValue, isDemo: true)
            let activity = try Activity.request(attributes: attributes, content: sample.content(), pushType: nil)
            sessions[sample] = Session(id: activity.id, lifecycleID: attributes.lifecycleID, step: DemoSample.Step())
            feedback[sample] = "Live Activity started"
        } catch {
            feedback[sample] = "Couldn’t start a Live Activity on this device."
        }
    }

    /// Send the sample again, as a push from Home Assistant would, with fresh timers.
    func update(_ sample: DemoSample) async {
        guard let session = sessions[sample], busy.insert(sample).inserted else { return }
        defer { busy.remove(sample) }
        await Self.updateActivity(session.id, content: sample.content(session.step))
        refresh()
        feedback[sample] = sessions[sample] == nil ? "The Live Activity ended." : "Live Activity updated"
    }

    func end(_ sample: DemoSample) async {
        guard let id = sessions[sample]?.id, busy.insert(sample).inserted else { return }
        defer { busy.remove(sample) }
        await Self.endActivity(id)
        refresh()
        feedback[sample] = "Live Activity ended"
    }

    /// A button on a demo activity. Here the sample plays the part of the Home Assistant action.
    func press(_ button: String, for lifecycleID: UUID) async {
        refresh()
        guard let (sample, session) = sessions.first(where: { $0.value.lifecycleID == lifecycleID }).map({ ($0.key, $0.value) }) else { return }
        guard let next = sample.next(session.step, pressed: button) else {
            await end(sample)
            return
        }
        sessions[sample]?.step = next
        await update(sample)
    }

    // Resolve the ActivityKit handle on the same executor used for its async methods.
    // Only the activity ID and Sendable content cross from the main actor.
    @concurrent private static func updateActivity(_ id: String, content: ActivityContent<HomeActivity.ContentState>) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.id == id && $0.attributes.isDemo }) else { return }
        await activity.update(content)
    }

    @concurrent private static func endActivity(_ id: String) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.id == id && $0.attributes.isDemo }) else { return }
        await activity.end(activity.content, dismissalPolicy: .immediate)
    }

    private func isActiveDemo(_ activity: Activity<HomeActivity>) -> Bool {
        activity.attributes.isDemo && isCurrent(activity.activityState)
    }

    private func isCurrent(_ state: ActivityState) -> Bool {
        state == .active || state == .stale
    }
}
