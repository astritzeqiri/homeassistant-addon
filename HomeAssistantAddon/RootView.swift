import ActivityKit
import SwiftUI

struct DemoRoute: Equatable {
    let id = UUID()
    let url: URL
}

struct RootView: View {
    var route: DemoRoute?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.scenePhase) private var scenePhase
    @State private var demo = DemoActivities.shared
    @State private var kind = ActivityKind.waste
    @State private var scenario = DemoScenario.combined
    @State private var surface = PreviewSurface.lockScreen
    @AppStorage("demo.packaging") private var packaging = PackagingContainer.bin
    @AppStorage("demo.showJobName") private var showJobName = false
    @State private var previewDate = Date.now
    @State private var details: DemoDetails.Selection?

    private var accent: Color { Theme.accent(for: scheme) }
    private var current: DemoActivities.Session? { demo.sessions[kind] }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                heading
                activityPicker
                gallery
                options
                controls
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 24)
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.background(for: scheme).ignoresSafeArea())
        .tint(accent)
        .onChange(of: kind) { _, selected in
            scenario = selected == .waste ? .combined : DemoScenario.choices(for: selected)[0]
            previewDate = .now
        }
        .onChange(of: scenario) { previewDate = .now }
        .onChange(of: scenePhase, initial: true) { _, phase in
            if phase == .active { demo.refresh() }
        }
        .onChange(of: route, initial: true) { _, route in
            guard let url = route?.url else { return }
            guard url.scheme == "home-live-demo", url.host == "activity",
                  let selected = ActivityKind(rawValue: url.lastPathComponent) else { return }
            demo.refresh()
            kind = selected
            let fallback = DemoScenario.choices(for: selected)[0].content(for: selected, packaging: packaging, showJobName: showJobName, now: .now)
            details = DemoDetails.Selection(demo.sessions[selected]?.content ?? fallback)
        }
        .sheet(item: $details) { selection in
            DemoDetails(selection: selection)
        }
        .task { await demo.observeAuthorization() }
        .task(id: current?.id) {
            if let current { await demo.observe(current.id) }
        }
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 7) {
            Label("Offline demo", systemImage: "house")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(accent)
            Text("Live Activities")
                .font(.system(.largeTitle, design: .rounded, weight: .bold))
                .accessibilityAddTraits(.isHeader)
            Text("Preview waste collection, 3D printing, watering, and activities defined in Home Assistant on your Lock Screen or Dynamic Island.")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
    }

    private var activityPicker: some View {
        Picker("Activity type", selection: $kind) {
            ForEach(ActivityKind.allCases) { choice in
                Text(choice.shortName).tag(choice)
            }
        }
        .pickerStyle(.segmented)
        .accessibilityIdentifier("activity-type")
    }

    private var gallery: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Preview").font(.headline).accessibilityAddTraits(.isHeader)
                Spacer()
                Menu {
                    Picker("Scenario", selection: $scenario) {
                        ForEach(DemoScenario.choices(for: kind)) { example in Text(example.title).tag(example) }
                    }
                } label: {
                    Label(scenario.title, systemImage: "chevron.down")
                        .labelStyle(TrailingIconStyle())
                        .font(.subheadline.weight(.semibold))
                }
                .accessibilityLabel("Scenario")
                .accessibilityValue(scenario.title)
                .accessibilityIdentifier("scenario-picker")
            }

            Picker("Presentation", selection: $surface) {
                ForEach(PreviewSurface.allCases) { choice in Text(choice.title).tag(choice) }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("presentation-picker")

            PreviewPanel(surface: surface, payload: content(at: previewDate).state.payload, stale: scenario == .stale)
                .accessibilityIdentifier("activity-preview")

            if kind == .waste && scenario == .multiple {
                Button("View all collection items") { details = DemoDetails.Selection(content(at: previewDate)) }
                    .font(.subheadline.weight(.semibold))
            }
        }
    }

    @ViewBuilder private var options: some View {
        switch kind {
        case .waste:
            Picker("Packaging container", selection: $packaging) {
                ForEach(PackagingContainer.allCases) { choice in Text(choice.title).tag(choice) }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("packaging-picker")
        case .printer:
            Toggle("Show job name on the Lock Screen", isOn: $showJobName)
                .font(.subheadline)
                .accessibilityIdentifier("job-privacy")
        case .irrigation, .custom:
            EmptyView()
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("On this iPhone").font(.headline).accessibilityAddTraits(.isHeader)
                Spacer()
                if current != nil {
                    Label("Active", systemImage: "circle.fill")
                        .font(.caption.weight(.semibold)).foregroundStyle(accent)
                }
            }

            if !demo.enabled {
                Label("Live Activities are unavailable or turned off for this app. Check the app’s settings on your iPhone.", systemImage: "info.circle")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else if let feedback = demo.feedback[kind] {
                Text(feedback).font(.footnote).foregroundStyle(.secondary)
            } else {
                Text("Start the selected example, then leave the app to view it.")
                    .font(.footnote).foregroundStyle(.secondary)
            }

            if current == nil {
                Button {
                    demo.start(content(at: .now))
                } label: {
                    Label("Start Live Activity", systemImage: "play.fill").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!demo.enabled)
                .accessibilityIdentifier("start-activity")
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack { activeButtons }
                    VStack { activeButtons }
                }
                .disabled(demo.busy.contains(kind))
            }
        }
        .controlSize(.large)
        .contentTransition(.identity)
    }

    @ViewBuilder private var activeButtons: some View {
        Button {
            let selected = content(at: .now)
            Task { await demo.update(selected) }
        } label: {
            Label("Update Activity", systemImage: "arrow.clockwise").frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        .accessibilityIdentifier("update-activity")

        Button {
            let selected = kind
            Task { await demo.end(selected) }
        } label: {
            Label("End", systemImage: "stop.fill")
        }
        .buttonStyle(.bordered)
        .accessibilityIdentifier("end-activity")
    }

    private func content(at date: Date) -> ActivityContent<HomeActivity.ContentState> {
        scenario.content(for: kind, packaging: packaging, showJobName: showJobName, now: date)
    }
}

private struct DemoDetails: View {
    struct Selection: Identifiable {
        let content: ActivityContent<HomeActivity.ContentState>
        var id: ActivityKind { content.state.payload.kind }

        init(_ content: ActivityContent<HomeActivity.ContentState>) {
            self.content = content
        }
    }

    let selection: Selection
    @Environment(\.dismiss) private var dismiss
    private var payload: ActivityPayload { selection.content.state.payload }

    var body: some View {
        NavigationStack {
            List {
                if case .waste(let pickup) = payload {
                    Section("Collection items") {
                        ForEach(pickup.items, id: \.self) { item in
                            VStack(alignment: .leading, spacing: 3) {
                                Text(item.english).font(.headline)
                                Text(item.slovenian).font(.subheadline)
                                Text(pickup.container(for: item)).font(.caption).foregroundStyle(.secondary)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                    LabeledContent("Ready by", value: pickup.readyBy.formatted(.dateTime.hour().minute()))
                } else {
                    ActivityCard(payload: payload, stale: selection.content.staleDate.map { $0 <= .now } ?? false)
                }
            }
            .navigationTitle(payload.kind.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}

private enum PreviewSurface: String, CaseIterable, Identifiable {
    case lockScreen, expanded, compact, minimal

    var id: Self { self }

    var title: String {
        switch self {
        case .lockScreen: "Lock Screen"
        case .expanded: "Expanded"
        case .compact: "Compact"
        case .minimal: "Minimal"
        }
    }
}

private struct PreviewPanel: View {
    let surface: PreviewSurface
    let payload: ActivityPayload
    let stale: Bool

    var body: some View {
        Group {
            switch surface {
            case .lockScreen:
                ActivityCard(payload: payload, stale: stale, showPreviewActions: true)
                    .padding(15)
                    .background(ActivityPalette.panel, in: RoundedRectangle(cornerRadius: 22))
            case .expanded:
                ActivityCard(payload: payload, stale: stale, showPreviewActions: true, expanded: true)
                    .padding(.horizontal, 19)
                    .padding(.top, 21)
                    .padding(.bottom, 14)
                    .background(.black, in: RoundedRectangle(cornerRadius: 34))
                    .environment(\.colorScheme, .dark)
            case .compact, .minimal:
                HStack(spacing: 0) {
                    ActivityMark(payload: payload, stale: stale).padding(.horizontal, 11)
                    if surface == .compact {
                        Spacer(minLength: 48)
                        ActivityGlance(payload: payload, stale: stale).padding(.horizontal, 11)
                    }
                }
                .frame(height: 37)
                .fixedSize(horizontal: true, vertical: false)
                .foregroundStyle(.white)
                .background(.black, in: Capsule())
                .environment(\.colorScheme, .dark)
                .frame(maxWidth: .infinity, minHeight: 140)
            }
        }
        .frame(maxWidth: .infinity)
        .background(.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: 24))
        .overlay {
            RoundedRectangle(cornerRadius: 24).strokeBorder(.primary.opacity(0.09), lineWidth: 1)
                .allowsHitTesting(false)
        }
    }
}

private struct TrailingIconStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 5) {
            configuration.title
            configuration.icon.font(.caption2.weight(.bold))
        }
    }
}
