import SwiftUI

/// Registration health for remote Live Activities on one installation.
/// Shows what HA and APNs reported, and never presents provider acceptance as delivery.
struct RemoteActivitiesSection: View {
    let profile: HAProfile
    @Environment(RemoteActivities.self) private var remote
    @State private var detail: String?
    @State private var confirmRemove = false
    @State private var showDetails = false

    private var summary: RemoteDeviceSummary? { remote.summaries[profile.id] }
    private var busy: Bool { remote.busy.contains(profile.id) }

    var body: some View {
        Group {
            setup
            if let summary { activities(summary) }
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

    // MARK: Setup

    @ViewBuilder private var setup: some View {
        Section {
            if summary != nil {
                let problems = remote.problems(for: profile.id)
                if problems.isEmpty {
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(remote.status(for: profile).title)
                            Text("Home Assistant can start Live Activities and send notifications.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    } icon: {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                    }
                } else {
                    ForEach(problems, id: \.self) { problem in
                        Label {
                            Text(problem)
                        } icon: {
                            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                        }
                    }
                }
            } else {
                Label {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(busy ? "Registering this iPhone…" : "Not registered")
                        Text("Register this iPhone so Home Assistant can show Live Activities and send notifications.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } icon: {
                    Image(systemName: "iphone.slash").foregroundStyle(.secondary)
                }
                if profile.liveActivityDeviceID != nil {
                    Button("Refresh registration") { run { try await remote.register(profile) } }.disabled(busy)
                } else {
                    Button("Register this iPhone") { run { try await remote.register(profile) } }.disabled(busy)
                }
            }
            if let failure = remote.failures[profile.id] {
                Label {
                    Text(failure)
                } icon: {
                    Image(systemName: "xmark.octagon.fill").foregroundStyle(.red)
                }
                .font(.callout)
            }
            DisclosureGroup("Details", isExpanded: $showDetails) {
                LabeledContent("Live Activities", value: remote.activitiesEnabled ? "Allowed" : "Off in Settings")
                LabeledContent("Notifications", value: remote.notificationsAllowed ? "Allowed" : remote.notificationsUndecided ? "Not asked yet" : "Off in Settings")
                LabeledContent("Push-to-start token", value: remote.hasPushToStartToken ? "Available" : "Not issued yet")
                LabeledContent("Notification token", value: remote.hasNotificationToken ? "Available" : "Not issued yet")
                if let summary {
                    LabeledContent("Home Assistant", value: summary.pushToStartRegistered ? "Token synced" : "Waiting for token")
                    if let notifications = summary.notifications {
                        LabeledContent("Notification delivery", value: LiveActivityWire.deliveryTitle(notifications))
                    }
                    LabeledContent("APNs environment", value: summary.environment.capitalized)
                }
            }
        } header: {
            Text("Live Activities")
        }
        .listRowBackground(Theme.row)
    }

    // MARK: Activities

    private func activities(_ summary: RemoteDeviceSummary) -> some View {
        let running = summary.custom.filter { $0.state != "idle" && $0.state != "disabled" }
        let resting = summary.custom.filter { $0.state == "idle" || $0.state == "disabled" }
        let unmatched = summary.latest.flatMap { latest in
            summary.custom.contains { $0.id == Self.template(latest.key) } ? nil : latest
        }
        return Section {
            if summary.custom.isEmpty && unmatched == nil {
                Text("No activities yet. Design them in Home Assistant under Live Activities in the sidebar.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            ForEach(running) { activity in row(activity, latest: summary.latest) }
            if let unmatched {
                ActivityRow(name: Self.title(Self.template(unmatched.key)),
                            state: unmatched.phase,
                            detail: LiveActivityWire.deliveryTitle(unmatched.delivery))
            }
            ForEach(resting) { activity in row(activity, latest: nil) }
            Button("Refresh", systemImage: "arrow.clockwise") { run { try await remote.refresh(profile.id) } }
                .disabled(busy)
            Button("Remove this iPhone", systemImage: "trash", role: .destructive) { confirmRemove = true }
                .disabled(busy)
        } header: {
            Text("Activities")
        } footer: {
            Text("Show again restores an activity that was dismissed. Unconfirmed starts are not resent: repeated starts can reach iOS’s delivery limit.")
        }
        .listRowBackground(Theme.row)
    }

    private func row(_ activity: RemoteDeviceSummary.Custom, latest: RemoteDeviceSummary.Activity?) -> some View {
        let active = activity.state == "active"
        let state = LiveActivityWire.rowState(activity.state, delivery: activity.delivery)
        let waiting = state == "unconfirmed_start"
        // The row state already says the start is unconfirmed; only add what it doesn't.
        var note = active && activity.delivery != "awaiting_update_token" ? activity.delivery.map(LiveActivityWire.deliveryTitle) : nil
        if active, !waiting, let latest, Self.template(latest.key) == activity.id, latest.phase == "active", !latest.updateToken {
            note = [note, "No update token yet"].compactMap { $0 }.joined(separator: " · ")
        }
        return ActivityRow(name: activity.name, state: state, detail: note) {
            if active, activity.lifecycleID != nil {
                Button("Show again") { run { self.detail = try await remote.restore(activity, on: profile) } }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(busy || !remote.activitiesEnabled || waiting)
                    .accessibilityLabel("Show \(activity.name) again")
            }
        }
    }

    /// `custom:<template>:<run>` → `<template>`.
    private static func template(_ key: String) -> String {
        let parts = key.split(separator: ":")
        return parts.count > 1 ? String(parts[1]) : key
    }

    private static func title(_ id: String) -> String {
        id.replacingOccurrences(of: "_", with: " ").replacingOccurrences(of: "-", with: " ").capitalized
    }

    private func run(_ action: @escaping @MainActor () async throws -> Void) {
        Task {
            do { try await action() }
            catch { detail = HAHub.message(error) }
        }
    }
}

/// The one-line Live Activity status of an installation, shared by the server list and its screen.
struct LiveActivityStatus: Equatable {
    enum Tone { case good, attention, failure, quiet }

    let title: String
    let tone: Tone

    var color: Color {
        switch tone {
        case .good: .green
        case .attention: .orange
        case .failure: .red
        case .quiet: .secondary
        }
    }
}

extension RemoteActivities {
    /// What still stands between this iPhone and a working Live Activity, most important first.
    func problems(for profileID: UUID) -> [String] {
        var list: [String] = []
        if !activitiesEnabled { list.append("Live Activities are off in Settings.") }
        if notificationsUndecided { list.append("Notifications are not allowed yet.") }
        else if !notificationsAllowed { list.append("Notifications are off in Settings.") }
        guard let summary = summaries[profileID] else { return list }
        if summary.providerEnvironment == nil {
            list.append("Home Assistant has no APNs provider configured yet.")
        } else if let provider = summary.providerEnvironment, provider != summary.environment {
            list.append("Home Assistant’s provider uses \(provider) and this build uses \(summary.environment). Pushes are held.")
        }
        if !summary.pushToStartRegistered { list.append("Waiting for this iPhone’s push-to-start token.") }
        if let notifications = summary.notifications, notifications != "ready" {
            list.append(LiveActivityWire.deliveryTitle(notifications) + ".")
        }
        if summary.custom.contains(where: { LiveActivityWire.rowState($0.state, delivery: $0.delivery) == "unconfirmed_start" }) {
            list.append("A started activity hasn’t appeared on this iPhone yet.")
        }
        return list
    }

    func status(for profile: HAProfile) -> LiveActivityStatus {
        if profile.endpoints.allSatisfy(\.needsSignIn) { return .init(title: "Sign-in required", tone: .attention) }
        if failures[profile.id] != nil { return .init(title: "Couldn’t check Live Activities", tone: .failure) }
        guard profile.liveActivityDeviceID != nil else { return .init(title: "Live Activities not set up", tone: .quiet) }
        guard let summary = summaries[profile.id] else { return .init(title: "Checking Live Activities…", tone: .quiet) }
        let issues = problems(for: profile.id)
        if let first = issues.first {
            let title = issues.count == 1 ? String(first.dropLast(first.hasSuffix(".") ? 1 : 0)) : "\(issues.count) things need attention"
            return .init(title: title, tone: .attention)
        }
        let running = summary.custom.filter { LiveActivityWire.rowState($0.state, delivery: $0.delivery) == "active" }
        return switch running.count {
        case 0: .init(title: "Ready", tone: .good)
        case 1: .init(title: "Ready · \(running[0].name) running", tone: .good)
        default: .init(title: "Ready · \(running.count) running", tone: .good)
        }
    }
}

/// One activity: a coloured status dot, its name, its state and an optional trailing action.
private struct ActivityRow<Accessory: View>: View {
    let name: String
    let state: String
    let detail: String?
    @ViewBuilder var accessory: Accessory

    init(name: String, state: String, detail: String?, @ViewBuilder accessory: () -> Accessory = { EmptyView() }) {
        self.name = name
        self.state = state
        self.detail = detail
        self.accessory = accessory()
    }

    private var color: Color {
        switch state {
        case "active": .green
        case "idle", "disabled", "ended": .secondary
        case "waiting_for_state", "waiting_for_start", "update_held", "unconfirmed_start": .orange
        default: .red
        }
    }

    private var resting: Bool { state == "idle" || state == "disabled" }

    var body: some View {
        HStack(spacing: 12) {
            HStack(spacing: 12) {
                Circle().fill(color).frame(width: 9, height: 9).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).foregroundStyle(resting ? .secondary : .primary)
                    Text(LiveActivityWire.deliveryTitle(state))
                        .font(.caption).foregroundStyle(.secondary)
                    if let detail {
                        Text(detail).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            accessory
        }
    }
}
