import ActivityKit
import Foundation
import Observation
import UIKit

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
    /// Each registered installation answers active, ended, or unknown. Offline means no answer.
    static func localAction(_ answers: [String]) -> LocalAction {
        if answers.contains("active") { return .keep }
        if answers.contains("ended") { return .end }
        return !answers.isEmpty && answers.allSatisfy { $0 == "unknown" } ? .end : .keep
    }

    static func deliveryTitle(_ status: String) -> String {
        switch status {
        case "scheduled": "Scheduled"
        case "accepted_by_provider": "Accepted by APNs. Not proof of display."
        case "start_unconfirmed": "Start outcome unknown. Not resent."
        case "awaiting_update_token": "Waiting for this iPhone’s update token"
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
        case "update_held": "Update held to limit pushes"
        case "run_over": "Reached its time limit"
        case "idle": "Not running"
        case "active": "Running"
        case "disabled": "Turned off in Home Assistant"
        case "waiting_for_state", "waiting_for_start": "Waiting for Home Assistant"
        case "content_invalid": "Its content could not be built"
        case "no_devices": "No phone to show it on"
        default: status.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }
}

extension HAMappings {
    /// The admin waste configuration sent to the integration for one recipient phone.
    func wasteConfiguration(deviceID: String, enabled: Bool) -> HAJSON {
        var keys: [String: HAJSON] = [:]
        for (kind, key) in pickupKeys where !key.isEmpty { keys[kind.rawValue] = .string(key) }
        var calendarMap: [String: HAJSON] = [:]
        for (kind, entity) in calendars { calendarMap[kind.rawValue] = .string(entity) }
        return .object([
            "enabled": .bool(enabled),
            "device_id": .string(deviceID),
            "source": .string(wasteSource == .calendars ? "calendars" : "sensor"),
            "sensor": .object([
                "entity_id": pickupSensor.map(HAJSON.string) ?? .null,
                "attribute": .string(pickupsAttribute.isEmpty ? "pickups" : pickupsAttribute),
                "keys": .object(keys)
            ]),
            "calendars": .object(calendarMap)
        ])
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
    let wasteRecipient: Bool
    let wasteItems: [String]
    let wasteExcluded: [String]
    let latest: Activity?
    /// Activities defined in Home Assistant's configuration.yaml that target this iPhone.
    let custom: [Custom]

    struct Custom: Identifiable, Equatable {
        let id: String
        let name: String
        let state: String
        let delivery: String?
    }

    init?(_ json: HAJSON) {
        guard let environment = json["environment"]?.string else { return nil }
        self.environment = environment
        providerEnvironment = json["provider_environment"]?.string
        pushToStartRegistered = json["push_to_start_token"]?.string == "registered"
        activitiesEnabled = json["activities_enabled"]?.bool ?? false
        wasteRecipient = json["waste_recipient"]?.bool ?? false
        wasteItems = json["waste"]?["items"]?.array?.compactMap(\.string) ?? []
        wasteExcluded = json["waste"]?["excluded"]?.array?.compactMap(\.string) ?? []
        custom = json["custom"]?.array?.compactMap { item in
            guard let id = item["id"]?.string, let name = item["name"]?.string else { return nil }
            let enabled = item["enabled"]?.bool ?? true
            return Custom(id: id, name: name, state: enabled ? (item["state"]?.string ?? "idle") : "disabled",
                          delivery: item["delivery"]?.string)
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
    let hub: HAHub
    private(set) var activitiesEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
    private(set) var hasPushToStartToken = false
    private(set) var summaries: [UUID: RemoteDeviceSummary] = [:]
    private(set) var failures: [UUID: String] = [:]
    private(set) var busy: Set<UUID> = []

    @ObservationIgnored private var pushToStartToken: String?
    @ObservationIgnored private var updateTokens: [String: String] = [:]
    @ObservationIgnored private var followed: Set<String> = []

    init(hub: HAHub) { self.hub = hub }

    private var registered: [HAProfile] { hub.profiles.filter { $0.liveActivityDeviceID != nil } }

    func run() async {
        await reconcile()
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await self.observeAuthorization() }
            group.addTask { await self.observePushToStart() }
            group.addTask { await self.observeNewActivities() }
        }
    }

    /// Relaunch and foreground reconciliation with `Activity.activities` and every bound installation.
    func reconcile() async {
        await hub.reload()
        activitiesEnabled = ActivityAuthorizationInfo().areActivitiesEnabled
        if let token = Activity<HomeActivity>.pushToStartToken {
            pushToStartToken = LiveActivityWire.hex(token)
            hasPushToStartToken = true
        }
        for profile in registered { try? await register(profile) }
        for activity in Activity<HomeActivity>.activities where !activity.attributes.isDemo {
            let lifecycle = activity.attributes.lifecycleID.uuidString
            if let token = activity.pushToken { updateTokens[lifecycle] = LiveActivityWire.hex(token) }
            follow(activity.id)
            await report(activityID: activity.id, lifecycle: lifecycle, state: LiveActivityWire.state(activity.activityState))
        }
    }

    func register(_ profile: HAProfile) async throws {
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
                "activity_types": .array([.string(ActivityKind.waste.rawValue), .string(ActivityKind.custom.rawValue)]),
                "custom_layout": .number(Double(CustomActivity.layoutVersion))
            ])
            guard let deviceID = result["device_id"]?.string else { throw HAError.invalidResponse }
            if deviceID != profile.liveActivityDeviceID { try await hub.setLiveActivityDevice(profile.id, deviceID) }
            if let token = pushToStartToken {
                _ = try await hub.command(profile, "home_live_activities/device/push_to_start_token",
                                          ["device_id": .string(deviceID), "token": .string(token)])
            }
            try await refresh(profile.id)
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

    /// Admin only on HA: make this iPhone the waste reminder recipient, or turn reminders off.
    func configureWaste(_ profile: HAProfile, enabled: Bool) async throws {
        guard let device = profile.liveActivityDeviceID else { return }
        busy.insert(profile.id)
        defer { busy.remove(profile.id) }
        _ = try await hub.command(profile, "home_live_activities/waste/configure",
                                  ["config": profile.mappings.wasteConfiguration(deviceID: device, enabled: enabled)])
        try await refresh(profile.id)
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
            for profile in registered {
                guard let device = profile.liveActivityDeviceID else { continue }
                _ = try? await hub.command(profile, "home_live_activities/device/push_to_start_token",
                                           ["device_id": .string(device), "token": .string(token)])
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
        for await data in activity.pushTokenUpdates {
            updateTokens[lifecycle] = LiveActivityWire.hex(data)
            await report(activityID: id, lifecycle: lifecycle, state: "active")
        }
    }

    private func followState(_ id: String) async {
        guard let activity = Self.remote(id) else { return }
        let lifecycle = activity.attributes.lifecycleID.uuidString
        for await state in activity.activityStateUpdates {
            let value = LiveActivityWire.state(state)
            await report(activityID: id, lifecycle: lifecycle, state: value)
            if value == "ended" || value == "dismissed" {
                updateTokens[lifecycle] = nil
                followed.remove(id)
                break
            }
        }
    }

    private func report(activityID: String, lifecycle: String, state: String) async {
        var answers: [String] = []
        for profile in registered {
            guard let device = profile.liveActivityDeviceID else { continue }
            let result = try? await hub.command(profile, "home_live_activities/activity/associate", [
                "device_id": .string(device), "lifecycle_id": .string(lifecycle), "activitykit_id": .string(activityID),
                "token": updateTokens[lifecycle].map(HAJSON.string) ?? .null, "state": .string(state)
            ])
            if let status = result?["status"]?.string { answers.append(status) }
        }
        if state == "active" || state == "stale", LiveActivityWire.localAction(answers) == .end {
            await Self.endLocally(activityID)
        }
        for profile in registered { try? await refresh(profile.id) }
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
