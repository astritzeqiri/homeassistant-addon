import SwiftUI

struct HAMappingView: View {
    let home: HAHub
    let profile: HAProfile

    @State private var draft: HAMappings
    @State private var catalog = HACatalog()
    @State private var loading = false
    @State private var saving = false
    @State private var checked = false
    @State private var pickups: [HAPickup] = []
    @State private var error: String?
    @State private var saved = false

    init(home: HAHub, profile: HAProfile) {
        self.home = home
        self.profile = profile
        _draft = State(initialValue: profile.mappings)
    }

    var body: some View {
        Form {
            Section("Home Assistant entities") {
                Button {
                    Task { await loadCatalog() }
                } label: {
                    if loading { ProgressView("Loading entities") }
                    else { Label("Reload entities", systemImage: "arrow.clockwise") }
                }
                .disabled(loading || saving)
                if !catalog.entities.isEmpty {
                    LabeledContent("Readable entities", value: "\(catalog.entities.count)")
                }
            }

            Section("Waste collection") {
                Picker("Source", selection: $draft.wasteSource) {
                    ForEach(HAMappings.WasteSource.allCases) { Text($0.title).tag($0) }
                }
                switch draft.wasteSource {
                case .calendars:
                    ForEach(HAMappings.eligibleWaste, id: \.self) { kind in
                        entityPicker(kind.english, selection: calendarBinding(kind), choices: entities(in: "calendar"))
                    }
                case .aggregateSensor:
                    entityPicker("Pickup sensor", selection: $draft.pickupSensor, choices: entities(in: "sensor"))
                    TextField("Pickup attribute", text: $draft.pickupsAttribute)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    ForEach(HAMappings.eligibleWaste, id: \.self) { kind in
                        LabeledContent(kind.english) {
                            TextField(kind.rawValue, text: keyBinding(kind))
                                .multilineTextAlignment(.trailing)
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                        }
                    }
                }

                Button("Check upcoming collections", systemImage: "calendar.badge.clock") {
                    var testProfile = profile
                    testProfile.mappings = draft
                    Task {
                        do { pickups = try await home.pickups(testProfile); checked = true }
                        catch { self.error = HAHub.message(error) }
                    }
                }
                if checked {
                    if pickups.isEmpty { Text("No upcoming collections found.").foregroundStyle(.secondary) }
                    ForEach(pickups.prefix(12)) { pickup in LabeledContent(pickup.kind.english, value: pickup.day) }
                }
            }

            Section("3D printer") {
                devicePicker(selection: $draft.printerDevice)
                let choices = equipmentEntities(for: draft.printerDevice)
                entityPicker("Print state", selection: $draft.printerState, choices: choices)
                entityPicker("Progress", selection: $draft.printerProgress, choices: choices)
                entityPicker("Time remaining", selection: $draft.printerRemaining, choices: choices)
                entityPicker("Pause script", selection: $draft.printerPauseScript, choices: entities(in: "script"))
                entityPicker("Resume script", selection: $draft.printerResumeScript, choices: entities(in: "script"))
            }

            Section("Irrigation") {
                devicePicker(selection: $draft.irrigationDevice)
                let choices = equipmentEntities(for: draft.irrigationDevice)
                entityPicker("Watering state", selection: $draft.irrigationState, choices: choices)
                entityPicker("Time remaining", selection: $draft.irrigationRemaining, choices: choices)
                entityPicker("Stop script", selection: $draft.irrigationStopScript, choices: entities(in: "script"))
                entityPicker("Extend script", selection: $draft.irrigationExtendScript, choices: entities(in: "script"))
            }

            Section {
                Button("Save mappings") {
                    saving = true
                    let value = draft
                    Task {
                        defer { saving = false }
                        do { try await home.update(profile.id, mappings: value); saved = true }
                        catch { self.error = HAHub.message(error) }
                    }
                }
                .disabled(saving)
                if saved { Label("Mappings saved", systemImage: "checkmark.circle") }
            } footer: {
                Text("Mappings are saved on this iPhone. The server screen follows mapped entities while it is open.")
            }
        }
        .navigationTitle("Activity mappings")
        .navigationBarTitleDisplayMode(.inline)
        .task { await loadCatalog() }
        .onChange(of: draft) { _, _ in saved = false; checked = false; pickups = [] }
        .alert("Home Assistant", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
    }

    private func loadCatalog() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do { catalog = try await home.catalog(profile) }
        catch is CancellationError {} catch { self.error = HAHub.message(error) }
    }

    private func entities(in domain: String) -> [HAEntity] { catalog.entities.filter { $0.domain == domain } }

    private func equipmentEntities(for device: String?) -> [HAEntity] {
        catalog.entities.filter { entity in
            !["script", "automation", "calendar", "lock", "alarm_control_panel"].contains(entity.domain) &&
                (device == nil || catalog.entityDevices[entity.id] == device)
        }
    }

    private func entityPicker(_ title: String, selection: Binding<String?>, choices: [HAEntity]) -> some View {
        Picker(title, selection: selection) {
            Text("None").tag(nil as String?)
            if let current = selection.wrappedValue, !choices.contains(where: { $0.id == current }) {
                Text(current).tag(Optional(current))
            }
            ForEach(choices) { entity in
                Text(entity.title).tag(Optional(entity.id))
            }
        }
    }

    private func devicePicker(selection: Binding<String?>) -> some View {
        Picker("Device filter", selection: selection) {
            Text("All available entities").tag(nil as String?)
            if let current = selection.wrappedValue, !catalog.devices.contains(where: { $0.id == current }) {
                Text("Saved device unavailable").tag(Optional(current))
            }
            ForEach(catalog.devices) { device in
                let area = device.area_id.flatMap { catalog.areas[$0] }
                Text(area.map { "\(device.title) · \($0)" } ?? device.title).tag(Optional(device.id))
            }
        }
    }

    private func calendarBinding(_ kind: WasteKind) -> Binding<String?> {
        Binding(get: { draft.calendars[kind] }, set: { draft.calendars[kind] = $0 })
    }

    private func keyBinding(_ kind: WasteKind) -> Binding<String> {
        Binding(get: { draft.pickupKeys[kind] ?? kind.rawValue }, set: { draft.pickupKeys[kind] = $0.isEmpty ? nil : $0 })
    }
}
