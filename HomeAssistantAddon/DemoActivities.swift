import ActivityKit
import Foundation
import Observation

@MainActor
@Observable
final class DemoActivities {
    static let shared = DemoActivities()

    struct Session: Identifiable {
        let id: String
        let content: ActivityContent<HomeActivity.ContentState>
    }

    private(set) var sessions: [ActivityKind: Session] = [:]
    private(set) var busy: Set<ActivityKind> = []
    private(set) var feedback: [ActivityKind: String] = [:]
    private(set) var enabled = ActivityAuthorizationInfo().areActivitiesEnabled

    private init() {
        refresh()
    }

    func refresh() {
        enabled = ActivityAuthorizationInfo().areActivitiesEnabled
        var current: [ActivityKind: Session] = [:]
        for activity in Activity<HomeActivity>.activities where isActiveDemo(activity) {
            current[activity.attributes.kind] = Session(id: activity.id, content: activity.content)
        }
        sessions = current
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

    func start(_ content: ActivityContent<HomeActivity.ContentState>) {
        refresh()
        let kind = content.state.payload.kind
        guard enabled, sessions[kind] == nil, !busy.contains(kind) else { return }
        do {
            let attributes = HomeActivity(lifecycleID: UUID(), kind: kind, isDemo: true)
            let activity = try Activity.request(attributes: attributes, content: content, pushType: nil)
            sessions[kind] = Session(id: activity.id, content: content)
            feedback[kind] = "Live Activity started"
        } catch {
            feedback[kind] = "Couldn’t start a Live Activity on this device."
        }
    }

    func update(_ content: ActivityContent<HomeActivity.ContentState>) async {
        let kind = content.state.payload.kind
        guard let id = sessions[kind]?.id, busy.insert(kind).inserted else { return }
        defer { busy.remove(kind) }
        await Self.updateActivity(id, content: content)
        refresh()
        feedback[kind] = sessions[kind] == nil ? "The Live Activity ended." : "Live Activity updated"
    }

    func end(_ kind: ActivityKind) async {
        guard let id = sessions[kind]?.id, busy.insert(kind).inserted else { return }
        defer { busy.remove(kind) }
        await Self.endActivity(id)
        refresh()
        feedback[kind] = "Live Activity ended"
    }

    func perform(_ action: DemoAction, for id: UUID) async {
        refresh()
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.attributes.isDemo && $0.attributes.lifecycleID == id }),
              activity.activityState == .active,
              activity.content.staleDate.map({ $0 > .now }) ?? true else { return }

        let now = Date.now
        var state = activity.content.state
        switch (state.payload, action) {
        case (.waste(var pickup), .markOut) where !pickup.prepared:
            pickup.prepared = true
            state.payload = .waste(pickup)
        case (.printer(var job), .pausePrint) where job.stage == .printing:
            job.pausedSeconds = max(0, Int(job.countdown?.end.timeIntervalSince(now) ?? 0))
            job.countdown = nil
            job.stage = .paused
            state.payload = .printer(job)
        case (.printer(var job), .resumePrint) where job.stage == .paused:
            job.countdown = ActivityCountdown(start: now, end: now.addingTimeInterval(Double(job.pausedSeconds ?? 0)))
            job.pausedSeconds = nil
            job.stage = .printing
            state.payload = .printer(job)
        case (.irrigation(var session), .stopWatering) where session.stage == .watering:
            session.stage = .inactive
            session.countdown = nil
            state.payload = .irrigation(session)
        case (.irrigation(var session), .extendWatering) where session.stage == .watering && !session.extended:
            guard let countdown = session.countdown, countdown.end > now else { return }
            session.countdown = ActivityCountdown(start: countdown.start, end: countdown.end.addingTimeInterval(300))
            session.extended = true
            state.payload = .irrigation(session)
        default:
            return
        }
        await update(ActivityContent(state: state, staleDate: activity.content.staleDate))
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
