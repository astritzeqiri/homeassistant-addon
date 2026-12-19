import SwiftUI

/// Registration health for remote Live Activities on one installation.
/// Shows what HA and APNs reported, and never presents provider acceptance as delivery.
struct RemoteActivitiesSection: View {
    let profile: HAProfile
    @Environment(RemoteActivities.self) private var remote
    @State private var detail: String?
    @State private var confirmRemove = false

    private var summary: RemoteDeviceSummary? { remote.summaries[profile.id] }
    private var busy: Bool { remote.busy.contains(profile.id) }

    var body: some View {
        Section {
            LabeledContent("Live Activities", value: remote.activitiesEnabled ? "Allowed" : "Off in Settings")
            LabeledContent("Push-to-start token", value: remote.hasPushToStartToken ? "Available" : "Not issued yet")
            if let summary {
                LabeledContent("Registered", value: summary.pushToStartRegistered ? "Token synced" : "Waiting for token")
                LabeledContent("APNs environment", value: summary.environment.capitalized)
                if let provider = summary.providerEnvironment, provider != summary.environment {
                    Label("The Home Assistant provider uses \(provider). Pushes for this build are held.", systemImage: "exclamationmark.triangle")
                        .font(.caption)
                } else if summary.providerEnvironment == nil {
                    Label("Home Assistant has no APNs provider configured yet.", systemImage: "exclamationmark.triangle")
                        .font(.caption)
                }
                if summary.wasteEnabled {
                    LabeledContent("Waste reminders", value: "This iPhone")
                    if !summary.wasteItems.isEmpty {
                        LabeledContent("Tonight", value: summary.wasteItems.compactMap { WasteKind(rawValue: $0)?.english }.joined(separator: ", "))
                        if summary.wastePrepared { Label("Bins are out", systemImage: "checkmark.circle") }
                    }
                    if let mode = summary.wasteAcknowledgement {
                        Picker("Household acknowledgement", selection: Binding(get: { mode }, set: { choice in
                            guard choice != mode else { return }
                            run { try await remote.configureWaste(profile, enabled: true, acknowledgement: choice) }
                        })) {
                            ForEach(WasteAcknowledgementMode.allCases, id: \.self) { choice in
                                Text(choice.title).tag(choice)
                            }
                        }
                        .disabled(busy)
                    }
                }
                ForEach(summary.custom) { activity in
                    VStack(alignment: .leading, spacing: 3) {
                        LabeledContent(activity.name, value: LiveActivityWire.deliveryTitle(activity.state))
                        if activity.state == "active", let delivery = activity.delivery {
                            Text(LiveActivityWire.deliveryTitle(delivery)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                if let latest = summary.latest {
                    VStack(alignment: .leading, spacing: 3) {
                        LabeledContent(latest.key, value: latest.phase.capitalized)
                        Text(LiveActivityWire.deliveryTitle(latest.delivery)).font(.caption).foregroundStyle(.secondary)
                        if latest.phase == "active" {
                            Text(latest.updateToken ? "Update token synced" : "No update token yet")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                Button(summary.wasteEnabled ? "Turn off waste reminders" : "Use this iPhone for waste reminders") {
                    run { try await remote.configureWaste(profile, enabled: !summary.wasteEnabled) }
                }
                .disabled(busy)
                Button("Remove this iPhone", role: .destructive) { confirmRemove = true }.disabled(busy)
            } else if profile.liveActivityDeviceID != nil {
                Button("Refresh registration") { run { try await remote.register(profile) } }.disabled(busy)
            } else {
                Button("Register this iPhone") { run { try await remote.register(profile) } }.disabled(busy)
            }
            if let failure = remote.failures[profile.id] {
                Text(failure).font(.caption).foregroundStyle(.secondary)
            }
        } header: {
            Text("Remote Live Activities")
        } footer: {
            Text("Waste reminders use the sources in Entity and waste mappings and require a Home Assistant administrator. Other activities are defined under home_live_activities in Home Assistant’s configuration.yaml. APNs acceptance is shown separately from what this iPhone reports.")
        }
        .task(id: profile.liveActivityDeviceID) {
            if profile.liveActivityDeviceID != nil { try? await remote.refresh(profile.id) }
        }
        .confirmationDialog("Remove this iPhone from Home Assistant?", isPresented: $confirmRemove, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { run { try await remote.unregister(profile) } }
        } message: { Text("Home Assistant ends its activities on this iPhone where it can and deletes its push tokens.") }
        .alert("Live Activities", isPresented: Binding(get: { detail != nil }, set: { if !$0 { detail = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(detail ?? "") }
    }

    private func run(_ action: @escaping @MainActor () async throws -> Void) {
        Task {
            do { try await action() }
            catch { detail = HAHub.message(error) }
        }
    }
}
