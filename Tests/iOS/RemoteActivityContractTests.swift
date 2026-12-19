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
        let start = try aps("waste-start.json")
        #expect(start["attributes-type"] as? String == "HomeActivity")
        let attributes = try JSONDecoder().decode(HomeActivity.self, from: reencode(try #require(start["attributes"])))
        #expect(attributes.kind == .waste)
        #expect(!attributes.isDemo)
        #expect(attributes.lifecycleID == UUID(uuidString: "0F6C2B9A-8E4D-4F30-92AB-45CD6F1C2B9A"))

        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(try #require(start["content-state"])))
        #expect(state.schemaVersion == 1)
        guard case .waste(let pickup) = state.payload else { Issue.record("Expected waste"); return }
        #expect(pickup.items == [.bio, .paper])
        #expect(pickup.packaging == .bin)
        #expect(!pickup.prepared)
        #expect(pickup.acknowledgementInstallationID == nil)
        // 06:00 in Europe/Ljubljana on the collection day.
        #expect(pickup.readyBy == ISO8601DateFormatter().date(from: "2026-12-21T05:00:00Z"))
    }

    @Test func swiftEncodingMatchesPublishedContentState() throws {
        for name in ["waste-start.json", "waste-update.json", "waste-end.json",
                     "custom-start.json", "custom-update.json", "custom-end.json"] {
            let published = try #require(try aps(name)["content-state"])
            let decoded = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(published))
            let encoder = JSONEncoder()
            encoder.outputFormatting = .sortedKeys
            let swift = try JSONSerialization.jsonObject(with: encoder.encode(decoded))
            #expect(try reencode(swift) == reencode(published), "\(name) content-state round-trips byte for byte")
        }
    }

    @Test func actionableWasteUsesItsInstallationForTheSchedule() throws {
        let value = try #require(try aps("waste-update.json")["content-state"])
        let decoded = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(value))
        guard case .waste(let pickup) = decoded.payload else {
            Issue.record("Expected a waste activity")
            return
        }
        let installation = String(repeating: "a", count: 32)
        #expect(pickup.acknowledgementInstallationID == installation)
        #expect(pickup.scheduleURL?.absoluteString == "home-live://waste/\(installation)")
        #expect(decoded.wasteFeedback == nil)
    }

    @Test @MainActor func acknowledgementChecksAfterAnUncertainWrite() async throws {
        for confirmed in [true, false] {
            var commits: [Bool] = []
            do {
                let result = try await RemoteActivities.requestAcknowledgement(["lifecycle_id": .string("fixture")]) {
                    fields, commit in
                    #expect(fields["lifecycle_id"] == .string("fixture"))
                    #expect(fields["commit"] == .bool(commit))
                    commits.append(commit)
                    if commit { throw HAError.commandUncertain }
                    return .object(["status": .string(commits.count == 3 && confirmed ? "acknowledged" : "ready")])
                }
                #expect(confirmed && result["status"] == .string("acknowledged"))
            } catch {
                #expect(!confirmed && error as? HAError == .commandUncertain)
            }
            #expect(commits == [false, true, false])
        }
    }

    @Test @MainActor func acknowledgementNeverWritesWhenTheInitialCheckIsOffline() async {
        var commits: [Bool] = []
        do {
            _ = try await RemoteActivities.requestAcknowledgement([:]) { _, commit in
                commits.append(commit)
                throw HAError.unavailable
            }
            Issue.record("Expected an offline error")
        } catch {
            #expect(error as? HAError == .unavailable)
        }
        #expect(commits == [false])
    }

    @Test func customStartDecodesIntoTheGenericLayout() throws {
        let start = try aps("custom-start.json")
        let attributes = try JSONDecoder().decode(HomeActivity.self, from: reencode(try #require(start["attributes"])))
        #expect(attributes.kind == .custom)
        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: reencode(try #require(start["content-state"])))
        guard case .custom(let activity) = state.payload else { Issue.record("Expected custom"); return }
        #expect(activity.layout == .progress)
        #expect(activity.tint == .teal)
        #expect(activity.fraction == 0.35)
        #expect(activity.visibleRows.map(\.label) == ["Spin"])
        #expect(activity.timer?.down == true)
        #expect(activity.timer?.end == ISO8601DateFormatter().date(from: "2026-12-20T15:10:00Z"))
    }

    @Test func customContentFromANewerIntegrationStillDecodes() throws {
        // A newer integration may send a style, accent or field this build does not know.
        let newer = #"{"schemaVersion":1,"payload":{"custom":{"template":"car","style":"chart","title":"Car","accent":"magenta","chart":[1,2,3],"progress":1.5}}}"#
        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(newer.utf8))
        guard case .custom(let activity) = state.payload else { Issue.record("Expected custom"); return }
        #expect(activity.layout == .standard)
        #expect(activity.tint == .blue)
        #expect(activity.fraction == 1)
        #expect(activity.visibleRows.isEmpty)
        #expect(CustomActivity.drawable("not.a.real.symbol.name") == nil)
        #expect(CustomActivity.drawable("washer.fill") == "washer.fill")
    }

    @Test func malformedPayloadIsRejected() throws {
        let twoKinds = #"{"schemaVersion":1,"payload":{"waste":{"items":[],"readyBy":0,"packaging":"bin","prepared":false},"printer":{}}}"#
        #expect(throws: DecodingError.self) { try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(twoKinds.utf8)) }
        let unknownKind = #"{"schemaVersion":1,"payload":{"waste":{"items":["metal"],"readyBy":0,"packaging":"bin","prepared":false}}}"#
        #expect(throws: DecodingError.self) { try JSONDecoder().decode(HomeActivity.ContentState.self, from: Data(unknownKind.utf8)) }
    }

    @Test func tokensAreLowercaseHex() {
        #expect(LiveActivityWire.hex(Data([0x00, 0xAB, 0x1F])) == "00ab1f")
    }

    @Test func localCleanupNeedsAnAuthoritativeAnswer() {
        #expect(LiveActivityWire.localAction([]) == .keep, "offline keeps the activity")
        #expect(LiveActivityWire.localAction(["unknown", "active"]) == .keep, "another installation owns it")
        #expect(LiveActivityWire.localAction(["ended"]) == .end)
        #expect(LiveActivityWire.localAction(["unknown", "unknown"]) == .end, "no installation recognizes it")
    }

    @Test func wasteConfigurationUsesSavedMappings() throws {
        var mappings = HAMappings()
        mappings.wasteSource = .aggregateSensor
        mappings.pickupSensor = "sensor.waste_pickups"
        mappings.pickupKeys = [.paper: "papir", .bio: ""]
        let config = mappings.wasteConfiguration(deviceID: "0123456789abcdef0123456789abcdef", enabled: true)
        #expect(config["source"]?.string == "sensor")
        #expect(config["sensor"]?["entity_id"]?.string == "sensor.waste_pickups")
        #expect(config["sensor"]?["keys"] == .object(["paper": .string("papir")]))
        #expect(config["enabled"]?.bool == true)
    }

    @Test func registrationSummaryReadsHomeAssistantStatus() throws {
        let json = try JSONDecoder().decode(HAJSON.self, from: Data("""
            {"environment":"development","provider_environment":"development","push_to_start_token":"registered",
             "activities_enabled":true,"waste_recipient":true,"waste":{"items":["bio","paper"],"excluded":["glass"]},
             "activities":[{"activity_key":"waste:2026-12-21","phase":"active","delivery":"accepted_by_provider",
             "update_token":"missing","observed_on_device":null}]}
            """.utf8))
        let summary = try #require(RemoteDeviceSummary(json))
        #expect(summary.pushToStartRegistered && summary.wasteRecipient)
        #expect(summary.wasteExcluded == ["glass"])
        #expect(summary.latest?.observed == false)
        #expect(LiveActivityWire.deliveryTitle("accepted_by_provider").contains("Not proof of display"))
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
