import Foundation
import Testing
@testable import HomeAssistantAddon

/// Decodes the published APNs examples with the Swift models, using Foundation's default
/// JSONDecoder as ActivityKit does for content state and attributes.
struct RemoteActivityContractTests {
    private static let examples = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("examples/apns")

    private func aps(_ name: String) throws -> [String: Any] {
        let data = try Data(contentsOf: Self.examples.appendingPathComponent(name))
        let root = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        let body = try #require(root["body"] as? [String: Any])
        return try #require(body["aps"] as? [String: Any])
    }

    private func reencode(_ value: Any) throws -> Data { try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]) }

    @Test func startPayloadDecodesIntoActivityModels() throws {
        let start = try aps("custom-start.json")
        #expect(start["attributes-type"] as? String == "HomeActivity")
        let attributes = try JSONDecoder().decode(HomeActivity.self, from: reencode(try #require(start["attributes"])))
        #expect(attributes.template == "washer")
        #expect(!attributes.isDemo)
        #expect(attributes.installationID == String(repeating: "a", count: 32))
        #expect(attributes.lifecycleID == UUID(uuidString: "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A"))

        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(try #require(start["content-state"])))
        #expect(state.schemaVersion == 2)
        #expect(state.pressed == nil && state.feedback == nil)
        let view = state.view
        #expect(view.blocks.map(\.type) == ["header", "progress", "columns", "buttons"])
        #expect(view.title == "Washing machine")
        #expect(view.firstProgress == 0.35)
        #expect(view.buttonIDs == ["pause", "stop"])
        #expect(view.url == "/lovelace/laundry")
        guard case .columns(let columns) = view.blocks[2], case .timer(let timer) = columns.items[0] else {
            Issue.record("Expected a timer column")
            return
        }
        #expect(timer.end == ISO8601DateFormatter().date(from: "2026-12-20T15:10:00Z"))
        #expect(view.trailing?.timer?.end == timer.end)
        #expect(view.minimal.progress == 0.35)
    }

    @Test func swiftEncodingMatchesPublishedContentState() throws {
        for name in ["custom-start.json", "custom-update.json", "custom-end.json"] {
            let published = try #require(try aps(name)["content-state"])
            let decoded = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(published))
            let encoder = JSONEncoder()
            encoder.outputFormatting = .sortedKeys
            let swift = try JSONSerialization.jsonObject(with: encoder.encode(decoded))
            #expect(try reencode(swift) == reencode(published), "\(name) content-state round-trips byte for byte")
        }
    }

    @Test func contentFromANewerIntegrationStillDecodes() throws {
        // A newer integration may send a block, colour or field this build does not know.
        let newer = #"{"schemaVersion":2,"view":{"template":"car","accent":"magenta","chart":[1],"blocks":[{"type":"chart","points":[1,2]},{"type":"header","title":"Car","glow":true},{"type":"progress","value":1.5}]}}"#
        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(newer.utf8))
        #expect(state.view.blocks.map(\.type) == ["chart", "header", "progress"])
        #expect(state.view.blocks.first == .unknown("chart"))
        #expect(state.view.title == "Car")
        #expect(state.view.firstProgress == 1)
        #expect(ActivityPalette.color("magenta", scheme: .light) == nil)
        #expect(ActivityPalette.color("#FF8800", scheme: .light) != nil)
        #expect(ActivityPalette.drawable("not.a.real.symbol.name") == nil)
        #expect(ActivityPalette.drawable("washer.fill") == "washer.fill")
    }

    @Test func malformedContentIsRejected() throws {
        let noType = #"{"schemaVersion":2,"view":{"template":"x","blocks":[{"title":"x"}]}}"#
        #expect(throws: DecodingError.self) { try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(noType.utf8)) }
        let badTimer = #"{"schemaVersion":2,"view":{"template":"x","blocks":[{"type":"timer","end":"soon"}]}}"#
        #expect(throws: DecodingError.self) { try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(badTimer.utf8)) }
    }

    @Test @MainActor func aPressIsRetriedOnceWithTheSameRequest() async throws {
        var sent: [[String: HAJSON]] = []
        let result = try await RemoteActivities.sendPress(["request_id": .string("fixture-1")]) { fields in
            sent.append(fields)
            if sent.count == 1 { throw HAError.commandUncertain }
            return .object(["status": .string("done")])
        }
        #expect(sent.count == 2 && sent[0] == sent[1])
        #expect(RemoteActivities.pressFeedback(result) == nil)
        #expect(RemoteActivities.pressFeedback(.object(["status": .string("closed")])) != nil)

        var offline = 0
        await #expect(throws: HAError.unavailable) {
            _ = try await RemoteActivities.sendPress([:]) { _ in offline += 1; throw HAError.unavailable }
        }
        #expect(offline == 1, "only an uncertain answer is retried")
    }

    @Test @MainActor func confirmedPressDisplaysResultWithoutWaitingForPush() throws {
        let before = DemoSample.waste.view()
        let after = DemoSample.waste.view(.init(done: true))
        let encoded = try JSONEncoder().encode(after)
        let json = try JSONDecoder().decode(HAJSON.self, from: encoded)
        let response = HAJSON.object(["status": .string("done"), "ended": .bool(false), "view": json])
        let confirmed = RemoteActivities.confirmedView(response, template: before.template)
        #expect(confirmed == after)
        var current = HomeActivity.ContentState(before)
        current.pressed = "done"
        let updated = RemoteActivities.confirmedState(current, expectedView: before, confirmedView: confirmed,
                                                      pressed: nil, feedback: nil)
        #expect(updated.view == after && updated.pressed == nil)
        var newer = after
        newer.accent = "blue"
        let preserved = RemoteActivities.confirmedState(HomeActivity.ContentState(newer), expectedView: before,
                                                        confirmedView: confirmed, pressed: nil, feedback: nil)
        #expect(preserved.view == newer)
        #expect(RemoteActivities.confirmedView(response, template: "another_activity") == nil)
        #expect(RemoteActivities.confirmedView(.object(["status": .string("failed"), "view": json]),
                                              template: before.template) == nil)
        #expect(RemoteActivities.confirmedView(.object(["status": .string("done")]), template: before.template) == nil)
    }

    @Test @MainActor func demoButtonsMoveTheSampleOn() {
        let step = DemoSample.Step()
        #expect(DemoSample.waste.next(step, pressed: "done")?.done == true)
        #expect(DemoSample.watering.next(step, pressed: "stop") == nil)
        for sample in DemoSample.allCases {
            let view = sample.view()
            #expect(view.template == sample.rawValue)
            #expect(!view.blocks.isEmpty)
        }
    }

    @Test func tokensAreLowercaseHex() {
        #expect(LiveActivityWire.hex(Data([0x00, 0xAB, 0x1F])) == "00ab1f")
    }

    @Test func ordinaryNotificationExampleCarriesAlertAndTapTarget() throws {
        let data = try Data(contentsOf: Self.examples.appendingPathComponent("notification-alert.json"))
        let root = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        let headers = try #require(root["headers"] as? [String: Any])
        let body = try #require(root["body"] as? [String: Any])
        let aps = try #require(body["aps"] as? [String: Any])
        let alert = try #require(aps["alert"] as? [String: Any])
        #expect(headers["apns-push-type"] as? String == "alert")
        #expect(headers["apns-topic"] as? String == "com.example.homeassistantaddon")
        #expect(alert["title"] as? String == "Washing machine")
        #expect(alert["body"] as? String == "Ready to unload")
        #expect(body["url"] as? String == "/lovelace/laundry")
        #expect(body["installation"] as? String == String(repeating: "a", count: 32))
    }

    @Test func localCleanupNeedsAnAuthoritativeAnswer() {
        #expect(LiveActivityWire.localAction([], asked: 1) == .keep, "offline keeps the activity")
        #expect(LiveActivityWire.localAction(["unknown", "active"], asked: 2) == .keep, "another installation owns it")
        #expect(LiveActivityWire.localAction(["ended"], asked: 2) == .end)
        #expect(LiveActivityWire.localAction(["unknown", "unknown"], asked: 2) == .end, "no installation recognizes it")
        #expect(LiveActivityWire.localAction(["unknown"], asked: 2) == .keep, "the offline home may own it")
        #expect(LiveActivityWire.localAction([], asked: 0) == .keep, "its home is not registered here")
    }

    @Test func onlyTheHomeThatStartedAnActivityIsToldAboutIt() {
        let homes = ["a", "b"].map {
            HAProfile(id: UUID(), name: $0, version: "2026.12.2", timeZone: "Europe/Ljubljana", endpoints: [],
                      preferredRole: .local, liveActivityDeviceID: "device-\($0)", liveActivityInstallationID: $0)
        }
        #expect(LiveActivityWire.owners(of: "b", in: homes).map(\.name) == ["b"])
        #expect(LiveActivityWire.owners(of: "c", in: homes).isEmpty)
        #expect(LiveActivityWire.owners(of: nil, in: homes).count == 2, "older integrations do not name the home")
    }

    @Test func registrationSummaryReadsHomeAssistantStatus() throws {
        let json = try JSONDecoder().decode(HAJSON.self, from: Data("""
            {"environment":"development","provider_environment":"development","push_to_start_token":"registered",
             "activities_enabled":true,"notifications":"ready",
             "custom":[{"id":"washer","name":"Washer","enabled":true,"state":"active","delivery":"accepted_by_provider"}],
             "activities":[{"activity_key":"custom:washer:20261220T140000Z","phase":"active","delivery":"accepted_by_provider",
             "update_token":"missing","observed_on_device":null}]}
            """.utf8))
        let summary = try #require(RemoteDeviceSummary(json))
        #expect(summary.pushToStartRegistered)
        #expect(summary.notifications == "ready")
        #expect(summary.custom.map(\.name) == ["Washer"])
        #expect(summary.custom.first?.lifecycleID == nil, "older integrations do not offer restore")
        #expect(summary.latest?.observed == false)
        #expect(LiveActivityWire.deliveryTitle("accepted_by_provider").contains("Not proof of display"))
    }

    @Test func activitySummaryReadsRestoreLifecycle() throws {
        let json = try JSONDecoder().decode(HAJSON.self, from: Data("""
            {"environment":"development","custom":[{"id":"washer","name":"Washer","state":"active",
             "lifecycle_id":"0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A"}]}
            """.utf8))
        let summary = try #require(RemoteDeviceSummary(json))
        #expect(summary.custom.first?.lifecycleID == "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A")
    }

    @Test func missingRemoteStartIsNotTreatedAsDismissal() throws {
        for delivery in ["scheduled", "awaiting_update_token", "start_unconfirmed", "awaiting_push_to_start_token"] {
            let json = HAJSON.object([
                "environment": .string("production"),
                "custom": .array([.object([
                    "id": .string("light"), "name": .string("Light"), "state": .string("active"),
                    "delivery": .string(delivery), "lifecycle_id": .string(UUID().uuidString)
                ])])
            ])
            let summary = try #require(RemoteDeviceSummary(json))
            #expect(LiveActivityWire.startIsUnconfirmed(summary.custom.first?.delivery))
            let row = LiveActivityWire.rowState("active", delivery: delivery)
            #expect(row == "unconfirmed_start", "an unconfirmed start is never shown as Running")
            #expect(LiveActivityWire.deliveryTitle(row) != "Running")
        }
        #expect(LiveActivityWire.rowState("active", delivery: "observed_on_device") == "active")
        #expect(LiveActivityWire.rowState("active", delivery: nil) == "active")
        #expect(LiveActivityWire.rowState("idle", delivery: "awaiting_update_token") == "idle")
        // A confirmed dismissal can still be restored. An accepted update must not
        // be mistaken for an unconfirmed start, since both use the same provider result.
        for delivery in ["dismissed_on_device", "observed_on_device", "accepted_by_provider"] {
            #expect(!LiveActivityWire.startIsUnconfirmed(delivery))
        }
        #expect(!LiveActivityWire.startIsUnconfirmed(nil), "older integrations remain compatible")
        #expect(LiveActivityWire.deliveryTitle("awaiting_update_token").contains("not yet confirmed"))
    }

    @Test func savedProfilesWithoutBindingStillDecode() throws {
        let profile = HAProfile(id: UUID(), name: "Home", version: "2026.12.2", timeZone: "Europe/Ljubljana", endpoints: [], preferredRole: .local)
        var object = try #require(try JSONSerialization.jsonObject(with: JSONEncoder().encode(profile)) as? [String: Any])
        object.removeValue(forKey: "liveActivityDeviceID")
        object.removeValue(forKey: "liveActivityInstallationID")
        let decoded = try JSONDecoder().decode(HAProfile.self, from: JSONSerialization.data(withJSONObject: object))
        #expect(decoded.liveActivityDeviceID == nil)
        #expect(decoded.liveActivityInstallationID == nil)
    }
}
