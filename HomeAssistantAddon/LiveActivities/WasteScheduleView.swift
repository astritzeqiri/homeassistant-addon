import SwiftUI

struct WasteScheduleView: View {
    let profile: HAProfile
    @Environment(RemoteActivities.self) private var remote
    @Environment(\.dismiss) private var dismiss
    @State private var pickups: [HAPickup]?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Group {
                if let error {
                    ContentUnavailableView("Schedule unavailable", systemImage: "calendar.badge.exclamationmark",
                                           description: Text(error))
                } else if let pickups {
                    if pickups.isEmpty {
                        ContentUnavailableView("No upcoming collections", systemImage: "calendar")
                    } else {
                        List(pickups) { pickup in LabeledContent(pickup.kind.english, value: pickup.day) }
                    }
                } else {
                    ProgressView("Loading collections")
                }
            }
            .navigationTitle("Waste schedule")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .task {
            do { pickups = try await remote.wasteSchedule(for: profile) }
            catch { self.error = HAHub.message(error) }
        }
    }
}
