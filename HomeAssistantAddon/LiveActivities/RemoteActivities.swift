import ActivityKit
import Foundation
import Observation
import UIKit
import UserNotifications

/// Pure pieces of the phone side of the dispatch contract, kept separate for tests.
enum LiveActivityWire {
    enum LocalAction: Equatable { case keep, end }

    static func hex(_ data: Data) -> String { data.map { String(format: "%02x", $0) }.joined() }

    /// The APNs environment this build was signed for. Debug builds use the sandbox.
    static func environment(_ bundle: Bundle = .main) -> String {
        bundle.object(forInfoDictionaryKey: "HAAPNsEnvironment") as? String == "production" ? "production" : "development"
    }

    static func state(_ state: ActivityState) -> String {
        switch state {
        case .ended: "ended"
        case .dismissed: "dismissed"
        case .stale: "stale"
        default: "active"
        }
    }

    /// Decide whether a remotely started activity still belongs to a live lifecycle.
    /// Each asked installation answers active, ended, or unknown. Offline means no answer, and
    /// "unknown" settles it only when every installation that was asked has answered.
    static func localAction(_ answers: [String], asked: Int) -> LocalAction {
        if answers.contains("active") { return .keep }
        if answers.contains("ended") { return .end }
        return asked > 0 && answers.count == asked && answers.allSatisfy { $0 == "unknown" } ? .end : .keep
    }

    /// The registrations to tell about an activity: the home that started it, never another one.
    /// An activity from an older integration does not name its home, so all of them are asked.
    static func owners(of installation: String?, in profiles: [HAProfile]) -> [HAProfile] {
        guard let installation else { return profiles }
        return profiles.filter { $0.liveActivityInstallationID == installation }
    }

    static func deliveryTitle(_ status: String) -> String {
        switch status {
        case "scheduled": "Scheduled"
        case "accepted_by_provider": "Accepted by APNs. Not proof of display."
        case "start_unconfirmed": "Start outcome unknown. Not resent."
        case "awaiting_update_token": "Start not yet confirmed by this iPhone"
        case "awaiting_push_to_start_token": "Waiting for this iPhone’s push-to-start token"
        case "observed_on_device": "Seen on this iPhone"
        case "live_activities_disabled": "Live Activities are off on this iPhone"
        case "environment_mismatch": "Provider uses a different APNs environment"
        case "provider_not_configured": "APNs provider is not configured in Home Assistant"
        case "retry_scheduled": "APNs unavailable. Retrying."
        case "push_to_start_token_rejected", "update_token_rejected": "APNs rejected this iPhone’s token"
        case "apns_rejected": "APNs rejected the request"
        case "delivery_failed": "Delivery failed after retries"
        case "dismissed_on_device", "ended_on_device": "Ended on this iPhone"
        case "expired_without_update_token": "Expired before an update token arrived"
        case "start_window_closed": "Window closed before it could start"
        case "not_supported_by_app": "Update the app to show this activity"
        case "ready": "Ready"
        case "app_update_needed": "Update the app to receive notifications"
        case "notifications_off": "Notifications are off on this iPhone"
        case "awaiting_notification_token": "Waiting for this iPhone’s notification token"
        case "notification_token_rejected": "APNs rejected this iPhone’s notification token"
        case "uncertain": "Delivery outcome unknown"
        case "update_held": "Update held to limit pushes"
        case "run_over": "Reached its time limit"
        case "idle": "Not running"
        case "active": "Running"
        case "unconfirmed_start": "Started in Home Assistant · not yet on this iPhone"
        case "disabled": "Turned off in Home Assistant"
        case "waiting_for_state", "waiting_for_start": "Waiting for Home Assistant"
        case "content_invalid": "Its content could not be built"
        case "no_devices": "No phone to show it on"
        default: status.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }

    /// An absent activity is not proof of dismissal when its remote start is still in flight.
    /// Replacing it sends another push-to-start and can exhaust iOS's separate start budget.
    /// `accepted_by_provider` is left out: updates to a confirmed activity report it too.
    static func startIsUnconfirmed(_ delivery: String?) -> Bool {
        switch delivery {
        case "scheduled", "start_unconfirmed", "awaiting_update_token", "awaiting_push_to_start_token": true
        default: false
        }
    }

    /// The state a custom activity row shows. "Running" means confirmed by this iPhone or
    /// at least not known to be unconfirmed; a start still in flight gets its own state.
    static func rowState(_ state: String, delivery: String?) -> String {
        state == "active" && startIsUnconfirmed(delivery) ? "unconfirmed_start" : state
    }
}

struct RemoteDeviceSummary: Equatable, Sendable {
    struct Activity: Equatable, Sendable {
        let key: String
        let phase: String
        let delivery: String
        let updateToken: Bool
        let observed: Bool
    }

    let pushToStartRegistered: Bool
    let environment: String
    let providerEnvironment: String?
    let activitiesEnabled: Bool
    let notifications: String?
    let latest: Activity?
    /// Activities designed in Home Assistant that target this iPhone.
    let custom: [Custom]

    struct Custom: Identifiable, Equatable {
        let id: String
        let name: String
        let state: String
        let delivery: String?
        let lifecycleID: String?
    }

    init?(_ json: HAJSON) {
        guard let environment = json["environment"]?.string else { return nil }
        self.environment = environment
        providerEnvironment = json["provider_environment"]?.string
        pushToStartRegistered = json["push_to_start_token"]?.string == "registered"
        activitiesEnabled = json["activities_enabled"]?.bool ?? false
        notifications = json["notifications"]?.string
        custom = json["custom"]?.array?.compactMap { item in
            guard let id = item["id"]?.string, let name = item["name"]?.string else { return nil }
            let enabled = item["enabled"]?.bool ?? true
            return Custom(id: id, name: name, state: enabled ? (item["state"]?.string ?? "idle") : "disabled",
                          delivery: item["delivery"]?.string, lifecycleID: item["lifecycle_id"]?.string)
        } ?? []
        latest = json["activities"]?.array?.first.flatMap { item in
            guard let key = item["activity_key"]?.string, let phase = item["phase"]?.string,
                  let delivery = item["delivery"]?.string else { return nil }
            return Activity(key: key, phase: phase, delivery: delivery,
                            updateToken: item["update_token"]?.string == "registered",
                            observed: item["observed_on_device"]?.string != nil)
        }
    }
}

/// Registers this iPhone with each connected installation and keeps its ActivityKit
/// tokens current. Tokens live in memory and in HA only; they are never logged or shown.
@MainActor
@Observable
final class RemoteActivities {
    static let shared = RemoteActivities(hub: HAHub(originsFile: RichNotification.originsFile()))

    let hub: HAHub
    private(set) var activitiesEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
    private(set) var hasPushToStartToken = false
    private(set) var notificationsAllowed = false
    /// iOS has not asked about notifications yet. It is asked once a server can send some.
    private(set) var notificationsUndecided = false
    var explainNotifications = false
    private(set) var hasNotificationToken = false
    private(set) var pendingDestination: HANavigation?
    private(set) var summaries: [UUID: RemoteDeviceSummary] = [:]
    private(set) var failures: [UUID: String] = [:]
    private(set) var busy: Set<UUID> = []

    @ObservationIgnored private var pushToStartToken: String?
    @ObservationIgnored private var notificationToken: String?
    @ObservationIgnored private var updateTokens: [String: String] = [:]
    @ObservationIgnored private var followed: Set<String> = []
    @ObservationIgnored private var pressing: Set<UUID> = []
    @ObservationIgnored private var running: Task<Void, Never>?
    @ObservationIgnored private var syncing: (task: Task<Void, Never>, since: ContinuousClock.Instant)?
    @ObservationIgnored private var enrolling: [UUID: Task<Void, Error>] = [:]
    /// What each registration was last told about notifications, to skip repeating it.
    @ObservationIgnored private var toldNotifications: [String: [String: HAJSON]] = [:]

    init(hub: HAHub) { self.hub = hub }

    private var registered: [HAProfile] { hub.profiles.filter { $0.liveActivityDeviceID != nil } }

    /// Begin listening, once per launch. iOS gives a background launch only a few seconds, so this
    /// must not wait for a window, nor for the network before it listens.
    func start() {
        guard running == nil else { return }
        running = Task { await run() }
    }

    private func run() async {
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await self.withBackgroundTime("Sync with Home Assistant") { await self.reconcile() } }
            group.addTask { await self.observeAuthorization() }
            group.addTask { await self.observePushToStart() }
            group.addTask { await self.observeNewActivities() }
        }
    }

    /// Ask iOS to let a request finish when the app is in the background, or about to go there.
    private func withBackgroundTime(_ name: String, _ work: () async -> Void) async {
        let time = BackgroundTime(name)
        await work()
        time.end()
    }

    func clearPendingDestination() {
        pendingDestination = nil
    }

    /// Relaunch and foreground reconciliation with `Activity.activities` and every bound installation.
    /// Launch and foreground ask at nearly the same time, so a request joins a sync that just
    /// began. One that began earlier may have missed something, so it is followed by another.
    func reconcile() async {
        while let current = syncing {
            let recent = ContinuousClock.now - current.since < .seconds(5)
            await current.task.value
            if recent { return }
        }
        let task = Task {
            await sync()
            syncing = nil
        }
        syncing = (task, .now)
        await task.value
    }

    private func sync() async {
        await clearInterruptedPresses()
        await hub.reload()
        activitiesEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
        if let token = Activity<HomeActivity>.pushToStartToken {
            pushToStartToken = LiveActivityWire.hex(token)
            hasPushToStartToken = true
        }
        await prepareNotifications()
        var reachable: Set<UUID> = []
        for profile in registered where (try? await enroll(profile)) != nil { reachable.insert(profile.id) }
        for activity in Activity<HomeActivity>.activities where !activity.attributes.isDemo {
            let lifecycle = activity.attributes.lifecycleID.uuidString
            if let token = activity.pushToken { updateTokens[lifecycle] = LiveActivityWire.hex(token) }
            follow(activity.id)
            await report(activityID: activity.id, lifecycle: lifecycle, installation: activity.attributes.installationID,
                         state: LiveActivityWire.state(activity.activityState), reachable: reachable)
        }
        for id in reachable { try? await refreshNotingFailure(id) }
    }

    /// iOS can stop the app while a press is in flight. The busy mark then has no request behind
    /// it and would keep the buttons disabled until the next push.
    private func clearInterruptedPresses() async {
        for activity in Activity<HomeActivity>.activities where !activity.attributes.isDemo {
            guard activity.content.state.pressed != nil, !pressing.contains(activity.attributes.lifecycleID) else { continue }
            await Self.render(activity.id, pressed: nil, feedback: Self.unconfirmedPress)
        }
    }

    func register(_ profile: HAProfile) async throws {
        try await enroll(profile)
        await prepareNotifications()
        try await refreshNotingFailure(profile.id)
    }

    /// Two overlapping registrations of a new phone would leave two in Home Assistant.
    private func enroll(_ profile: HAProfile) async throws {
        if let running = enrolling[profile.id] { return try await running.value }
        let current = hub.profiles.first { $0.id == profile.id } ?? profile
        let task = Task { try await sendRegistration(current) }
        enrolling[profile.id] = task
        defer { enrolling[profile.id] = nil }
        try await task.value
    }

    private func refreshNotingFailure(_ id: UUID) async throws {
        do { try await refresh(id) }
        catch {
            failures[id] = HAHub.message(error)
            throw error
        }
    }

    private func sendRegistration(_ profile: HAProfile) async throws {
        busy.insert(profile.id)
        defer { busy.remove(profile.id) }
        do {
            let result = try await hub.command(profile, "home_live_activities/device/register", [
                "device_id": profile.liveActivityDeviceID.map(HAJSON.string) ?? .null,
                "name": .string(UIDevice.current.model),
                "app_id": .string(Bundle.main.bundleIdentifier ?? "unknown"),
                "environment": .string(LiveActivityWire.environment()),
                "os_version": .string(UIDevice.current.systemVersion),
                "activities_enabled": .bool(ActivityAuthorizationInfo().areActivitiesEnabled),
                // What this build can draw, so Home Assistant never starts an activity it cannot show.
                "activity_types": .array([.string("custom")]),
                "custom_layout": .number(Double(ActivityView.layoutVersion))
            ], reuse: profile.liveActivityDeviceID != nil)
            guard let deviceID = result["device_id"]?.string,
                  let installationID = result["installation_id"]?.string else { throw HAError.invalidResponse }
            if deviceID != profile.liveActivityDeviceID || installationID != profile.liveActivityInstallationID {
                try await hub.setLiveActivityDevice(profile.id, deviceID, installationID: installationID)
            }
            if let token = pushToStartToken {
                _ = try await hub.command(profile, "home_live_activities/device/push_to_start_token",
                                          ["device_id": .string(deviceID), "token": .string(token)])
            }
            // After a launch iOS hands the token over a moment later. Until then Home Assistant
            // keeps the one it has instead of being told there is none.
            if !notificationsAllowed || notificationToken != nil || deviceID != profile.liveActivityDeviceID {
                try await uploadNotifications(profile, deviceID: deviceID)
            }
        } catch {
            failures[profile.id] = HAHub.message(error)
            throw error
        }
    }

    func refresh(_ profileID: UUID) async throws {
        guard let profile = hub.profiles.first(where: { $0.id == profileID }), let device = profile.liveActivityDeviceID else {
            summaries[profileID] = nil
            return
        }
        do {
            let status = try await hub.command(profile, "home_live_activities/device/status", ["device_id": .string(device)])
            summaries[profileID] = RemoteDeviceSummary(status)
            failures[profileID] = nil
            await ActivityImageSync.sync(status, profile: profile, hub: hub)
        } catch HAError.notFound {
            // HA removed this registration, for example from its administration.
            try await hub.setLiveActivityDevice(profileID, nil)
            summaries[profileID] = nil
            failures[profileID] = "Home Assistant no longer has this iPhone registered."
        }
    }

    func unregister(_ profile: HAProfile) async throws {
        guard let device = profile.liveActivityDeviceID else { return }
        busy.insert(profile.id)
        defer { busy.remove(profile.id) }
        _ = try await hub.command(profile, "home_live_activities/device/remove", ["device_id": .string(device)])
        try await hub.setLiveActivityDevice(profile.id, nil)
        summaries[profile.id] = nil
    }

    func restore(_ activity: RemoteDeviceSummary.Custom, on profile: HAProfile) async throws -> String {
        guard let device = profile.liveActivityDeviceID, let lifecycle = activity.lifecycleID else {
            return "Refresh the activity list and try again."
        }
        busy.insert(profile.id)
        defer { busy.remove(profile.id) }
        let visible = Activity<HomeActivity>.activities.contains {
            $0.attributes.installationID == profile.liveActivityInstallationID &&
            $0.attributes.lifecycleID.uuidString.caseInsensitiveCompare(lifecycle) == .orderedSame &&
            ($0.activityState == .active || $0.activityState == .stale)
        }
        if visible { return "This activity is already showing on this iPhone." }
        if LiveActivityWire.startIsUnconfirmed(activity.delivery) {
            // Do not turn a missing, unconfirmed start into a fabricated dismissal.
            // This used to let every tap consume another iOS push-to-start budget unit.
            try await refresh(profile.id)
            return "This iPhone hasn’t confirmed the last start yet, so nothing was resent. iOS limits how often activities can be started remotely, and repeated tries extend the wait."
        }
        // A dismissed activity may have disappeared from Activity.activities before
        // a relaunch. Only this explicit tap reports that absence as dismissal.
        _ = try await hub.command(profile, "home_live_activities/activity/associate", [
            "device_id": .string(device), "lifecycle_id": .string(lifecycle), "state": .string("dismissed")
        ])
        let result = try await hub.command(profile, "home_live_activities/activity/restore", [
            "device_id": .string(device), "lifecycle_id": .string(lifecycle)
        ])
        try await refresh(profile.id)
        if result["status"]?.string == "scheduled" {
            return "Requested from Home Assistant. Delivery may take a moment; check its status below."
        }
        return "This activity can no longer be restored. It may have finished or changed. Refresh and try again."
    }

    func profile(forInstallation installationID: String) -> HAProfile? {
        let matches = registered.filter { $0.liveActivityInstallationID == installationID }
        return matches.count == 1 ? matches.first : nil
    }

    /// Resolve the configured page using the sending installation, then hand HA pages to Companion.
    func destination(installation: String?, link: String?) -> HANavigation? {
        let profile = installation.flatMap(profile(forInstallation:))
        let endpoints = profile?.orderedEndpoints ?? []
        let preferred = endpoints.first(where: { !$0.needsSignIn }) ?? endpoints.first
        let origins = preferred.map { selected in
            [selected.origin] + endpoints.filter { $0.id != selected.id }.map(\.origin)
        } ?? []
        return HANavigation(link: link, origins: origins, serverName: profile?.name)
    }

    func setNotificationToken(_ token: String?) async {
        notificationToken = token
        hasNotificationToken = token != nil
        await uploadNotifications()
    }

    func openNotification(installation: String?, link: String?) async {
        await hub.reload()
        pendingDestination = destination(installation: installation, link: link)
    }

    /// A tap on a button of a notification. The automation that sent it decides what the button does.
    /// The app has no window then, so a problem is reported with a notification of its own.
    func pressNotification(installation: String?, notificationID: String?, action: String) async {
        let time = BackgroundTime("Send notification button")
        defer { time.end() }
        await hub.reload()
        guard let notificationID, let profile = installation.flatMap(profile(forInstallation:)),
              let device = profile.liveActivityDeviceID else {
            await Self.notifyPressFailed("Open the app and sign in to Home Assistant.")
            return
        }
        let fields: [String: HAJSON] = [
            "device_id": .string(device), "notification_id": .string(notificationID),
            "action": .string(action), "request_id": .string(UUID().uuidString)
        ]
        var problem: String?
        do {
            let result = try await Self.sendPress(fields) { fields in
                try await hub.command(profile, "home_live_activities/notification/press", fields, mayChangeState: true)
            }
            problem = Self.notificationPressProblem(result)
        } catch { problem = Self.notificationPressProblem(error) }
        if let problem { await Self.notifyPressFailed(problem) }
    }

    static func notificationPressProblem(_ result: HAJSON) -> String? {
        result["status"]?.string == "done" ? nil : "This button is no longer available."
    }

    static func notificationPressProblem(_ error: Error) -> String {
        guard let error = error as? HAError else { return unconfirmedPress }
        switch error {
        case .commandUncertain: return unconfirmedPress
        case .unavailable: return "Home Assistant is unreachable."
        case .integrationUnavailable: return "Update Home Live Activities in Home Assistant."
        case .forbidden, .notFound: return "This button is no longer available."
        default: return error.isAddressFailure ? "Home Assistant is unreachable." : "Open the app and sign in to Home Assistant."
        }
    }

    private static func notifyPressFailed(_ problem: String) async {
        let content = UNMutableNotificationContent()
        content.title = "The button did not work"
        content.body = problem
        content.sound = .default
        try? await UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: "press-failed", content: content, trigger: nil))
    }

    /// Ask iOS, after the app has explained why.
    func allowNotifications() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
        await prepareNotifications()
        if !notificationsAllowed { await uploadNotifications() }
    }

    private func prepareNotifications() async {
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        notificationsUndecided = status == .notDetermined
        notificationsAllowed = status == .authorized || status == .provisional || status == .ephemeral
        if notificationsAllowed {
            UIApplication.shared.registerForRemoteNotifications()
        } else {
            notificationToken = nil
            hasNotificationToken = false
            if notificationsUndecided, !registered.isEmpty { explainNotifications = true }
        }
    }

    private func uploadNotifications() async {
        for profile in registered {
            guard let device = profile.liveActivityDeviceID,
                  toldNotifications[device] != notificationFields(device) else { continue }
            try? await uploadNotifications(profile, deviceID: device)
            try? await refresh(profile.id)
        }
    }

    private func notificationFields(_ deviceID: String) -> [String: HAJSON] {
        ["device_id": .string(deviceID), "allowed": .bool(notificationsAllowed),
         "token": notificationToken.map(HAJSON.string) ?? .null]
    }

    private func uploadNotifications(_ profile: HAProfile, deviceID: String) async throws {
        let fields = notificationFields(deviceID)
        _ = try await hub.command(profile, "home_live_activities/device/notifications", fields)
        toldNotifications[deviceID] = fields
    }

    /// A tap on a button Home Assistant put in one of its activities. The action itself is
    /// defined in Home Assistant; this only says which button on which activity was pressed.
    func press(lifecycleID: UUID, buttonID: String) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: {
            $0.attributes.lifecycleID == lifecycleID && !$0.attributes.isDemo && $0.activityState == .active
        }), activity.content.state.view.buttonIDs.contains(buttonID), activity.content.state.pressed == nil,
              let installation = activity.attributes.installationID,
              pressing.insert(lifecycleID).inserted else { return }
        let activityID = activity.id
        let viewBeforePress = activity.content.state.view
        defer { pressing.remove(lifecycleID) }
        await Self.render(activityID, pressed: buttonID, feedback: nil)
        // iOS gives an intent about 30 seconds. Release the button before that, while the request
        // continues; its result still replaces this message if it arrives.
        let watchdog = Task {
            do { try await Task.sleep(for: Self.pressLimit) } catch { return }
            await Self.render(activityID, pressed: nil, feedback: Self.unconfirmedPress)
        }
        await hub.reload()
        guard let profile = profile(forInstallation: installation), let device = profile.liveActivityDeviceID else {
            watchdog.cancel()
            await watchdog.value
            await Self.render(activityID, pressed: nil, feedback: "Open the app and sign in to Home Assistant.")
            return
        }
        let fields: [String: HAJSON] = [
            "device_id": .string(device), "lifecycle_id": .string(lifecycleID.uuidString),
            "button_id": .string(buttonID), "request_id": .string(UUID().uuidString)
        ]
        let feedback: String?
        var confirmedView: ActivityView?
        do {
            let result = try await Self.sendPress(fields) { fields in
                try await hub.command(profile, "home_live_activities/activity/press", fields, mayChangeState: true)
            }
            feedback = Self.pressFeedback(result)
            confirmedView = Self.confirmedView(result, template: activity.attributes.template)
        } catch HAError.commandUncertain {
            feedback = Self.unconfirmedPress
        } catch let error as HAError where error == .unavailable || error.isAddressFailure {
            feedback = "Home Assistant is unreachable."
        } catch HAError.forbidden, HAError.notFound {
            feedback = "This activity is no longer running."
        } catch {
            feedback = "Open the app and sign in to Home Assistant."
        }
        watchdog.cancel()
        await watchdog.value
        // Apply the server-confirmed result even if the follow-up push is delayed.
        await Self.render(activityID, pressed: nil, feedback: feedback,
                          confirmedView: confirmedView, expectedView: viewBeforePress)
    }

    private static let unconfirmedPress = "Home Assistant did not confirm the press."
    private static let pressLimit = Duration.seconds(22)

    /// Send one press, and once more with the same request ID if the answer was lost.
    /// Home Assistant runs a request ID once, so the retry never runs the action twice.
    static func sendPress(_ fields: [String: HAJSON], send: ([String: HAJSON]) async throws -> HAJSON) async throws -> HAJSON {
        do { return try await send(fields) }
        catch HAError.commandUncertain { return try await send(fields) }
    }

    static func pressFeedback(_ result: HAJSON) -> String? {
        switch result["status"]?.string {
        case "done": nil
        case "closed": "This activity is no longer running."
        case "unsupported": "Home Assistant no longer has this button."
        case "failed" where result["reason"]?.string == "timeout": "Home Assistant took too long to respond."
        default: "Home Assistant could not run this action."
        }
    }

    static func confirmedView(_ result: HAJSON, template: String) -> ActivityView? {
        guard result["status"]?.string == "done", result["ended"] != .bool(true),
              let value = result["view"],
              let data = try? JSONEncoder().encode(value),
              let view = try? JSONDecoder().decode(ActivityView.self, from: data),
              view.template == template else { return nil }
        return view
    }

    nonisolated static func confirmedState(_ current: HomeActivity.ContentState, expectedView: ActivityView?,
                               confirmedView: ActivityView?, pressed: String?, feedback: String?) -> HomeActivity.ContentState {
        var state = current
        // Preserve a newer push that changed the card while the request was in flight.
        if let confirmedView, state.view == expectedView { state.view = confirmedView }
        state.pressed = pressed
        state.feedback = feedback
        return state
    }

    @concurrent private static func render(_ id: String, pressed: String?, feedback: String?,
                                          confirmedView: ActivityView? = nil, expectedView: ActivityView? = nil) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.id == id && !$0.attributes.isDemo }),
              activity.activityState == .active || activity.activityState == .stale else { return }
        let state = confirmedState(activity.content.state, expectedView: expectedView,
                                   confirmedView: confirmedView, pressed: pressed, feedback: feedback)
        guard state != activity.content.state else { return }
        await activity.update(ActivityContent(state: state, staleDate: activity.content.staleDate,
                                              relevanceScore: activity.content.relevanceScore))
    }

    // ActivityKit observation ------------------------------------------------

    private func observeAuthorization() async {
        for await enabled in ActivityAuthorizationInfo().activityEnablementUpdates {
            activitiesEnabled = enabled
            for profile in registered { try? await register(profile) }
        }
    }

    private func observePushToStart() async {
        for await data in Activity<HomeActivity>.pushToStartTokenUpdates {
            let token = LiveActivityWire.hex(data)
            guard token != pushToStartToken else { continue }
            pushToStartToken = token
            hasPushToStartToken = true
            await withBackgroundTime("Send start token") {
                if hub.profiles.isEmpty { await hub.reload() }
                for profile in registered {
                    guard let device = profile.liveActivityDeviceID else { continue }
                    _ = try? await hub.command(profile, "home_live_activities/device/push_to_start_token",
                                               ["device_id": .string(device), "token": .string(token)])
                }
            }
        }
    }

    private func observeNewActivities() async {
        for await activity in Activity<HomeActivity>.activityUpdates where !activity.attributes.isDemo {
            follow(activity.id)
        }
    }

    private func follow(_ id: String) {
        guard followed.insert(id).inserted else { return }
        Task { await self.followTokens(id) }
        Task { await self.followState(id) }
    }

    private func followTokens(_ id: String) async {
        guard let activity = Self.remote(id) else { return }
        let lifecycle = activity.attributes.lifecycleID.uuidString
        let installation = activity.attributes.installationID
        for await data in activity.pushTokenUpdates {
            updateTokens[lifecycle] = LiveActivityWire.hex(data)
            await report(activityID: id, lifecycle: lifecycle, installation: installation, state: "active")
        }
    }

    private func followState(_ id: String) async {
        guard let activity = Self.remote(id) else { return }
        let lifecycle = activity.attributes.lifecycleID.uuidString
        let installation = activity.attributes.installationID
        for await state in activity.activityStateUpdates {
            let value = LiveActivityWire.state(state)
            await report(activityID: id, lifecycle: lifecycle, installation: installation, state: value)
            if value == "ended" || value == "dismissed" {
                updateTokens[lifecycle] = nil
                followed.remove(id)
                break
            }
        }
    }

    private func report(activityID: String, lifecycle: String, installation: String?, state: String,
                        reachable: Set<UUID>? = nil) async {
        let time = BackgroundTime("Report activity")
        defer { time.end() }
        // Right after a launch the servers may not have been read yet.
        if hub.profiles.isEmpty { await hub.reload() }
        var answers: [String] = []
        let owners = LiveActivityWire.owners(of: installation, in: registered)
        for profile in owners where reachable?.contains(profile.id) ?? true {
            guard let device = profile.liveActivityDeviceID else { continue }
            let result = try? await hub.command(profile, "home_live_activities/activity/associate", [
                "device_id": .string(device), "lifecycle_id": .string(lifecycle), "activitykit_id": .string(activityID),
                "token": updateTokens[lifecycle].map(HAJSON.string) ?? .null, "state": .string(state)
            ])
            if let status = result?["status"]?.string { answers.append(status) }
        }
        if state == "active" || state == "stale", LiveActivityWire.localAction(answers, asked: owners.count) == .end {
            await Self.endLocally(activityID)
        }
        // A sync refreshes each home once, after all its activities.
        if reachable == nil { for profile in owners { try? await refresh(profile.id) } }
    }

    private static func remote(_ id: String) -> Activity<HomeActivity>? {
        Activity<HomeActivity>.activities.first { $0.id == id && !$0.attributes.isDemo }
    }

    // Resolve the handle on the executor used for its async method, as in the demo.
    @concurrent private static func endLocally(_ id: String) async {
        guard let activity = Activity<HomeActivity>.activities.first(where: { $0.id == id && !$0.attributes.isDemo }) else { return }
        await activity.end(activity.content, dismissalPolicy: .immediate)
    }
}

/// Extra running time from iOS, given back when the work is done or the time runs out.
@MainActor
private final class BackgroundTime {
    private var id = UIBackgroundTaskIdentifier.invalid

    init(_ name: String) {
        id = UIApplication.shared.beginBackgroundTask(withName: name) { [weak self] in
            MainActor.assumeIsolated { self?.end() }
        }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
