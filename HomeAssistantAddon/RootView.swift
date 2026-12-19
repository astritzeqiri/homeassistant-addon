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
    @State private var sample = DemoSample.washer
    @State private var surface = PreviewSurface.lockScreen
    @State private var previewDate = Date.now

    private var accent: Color { Theme.accent(for: scheme) }
    private var current: DemoActivities.Session? { demo.sessions[sample] }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                heading
                samplePicker
                gallery
                controls
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 24)
            .frame(maxWidth: 620)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.background(for: scheme).ignoresSafeArea())
        .tint(accent)
        .onChange(of: sample) { previewDate = .now }
        .onChange(of: scenePhase, initial: true) { _, phase in
            if phase == .active { demo.refresh() }
        }
        .onChange(of: route, initial: true) { _, route in
            guard let url = route?.url, url.scheme == "home-live-demo", url.host == "activity",
                  let selected = DemoSample(rawValue: url.lastPathComponent) else { return }
            demo.refresh()
            sample = selected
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
            Text("Home Assistant designs each activity from blocks: headers, progress, timers, rows, tiles and buttons. These examples use the same blocks.")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
    }

    private var samplePicker: some View {
        Picker("Example", selection: $sample) {
            ForEach(DemoSample.allCases) { choice in Text(choice.title).tag(choice) }
        }
        .pickerStyle(.segmented)
        .accessibilityIdentifier("activity-type")
    }

    private var gallery: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Preview").font(.headline).accessibilityAddTraits(.isHeader)
            Picker("Presentation", selection: $surface) {
                ForEach(PreviewSurface.allCases) { choice in Text(choice.title).tag(choice) }
            }
            .pickerStyle(.segmented)
            .accessibilityIdentifier("presentation-picker")

            PreviewPanel(surface: surface, view: sample.view(current?.step ?? .init(), now: previewDate))
                .accessibilityIdentifier("activity-preview")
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
            } else if let feedback = demo.feedback[sample] {
                Text(feedback).font(.footnote).foregroundStyle(.secondary)
            } else {
                Text("Start the example, then leave the app to view it. Its buttons work on the Lock Screen.")
                    .font(.footnote).foregroundStyle(.secondary)
            }

            if current == nil {
                Button {
                    demo.start(sample)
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
                .disabled(demo.busy.contains(sample))
            }
        }
        .controlSize(.large)
        .contentTransition(.identity)
    }

    @ViewBuilder private var activeButtons: some View {
        Button {
            let selected = sample
            Task { await demo.update(selected) }
        } label: {
            Label("Update Activity", systemImage: "arrow.clockwise").frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        .accessibilityIdentifier("update-activity")

        Button {
            let selected = sample
            Task { await demo.end(selected) }
        } label: {
            Label("End", systemImage: "stop.fill")
        }
        .buttonStyle(.bordered)
        .accessibilityIdentifier("end-activity")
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
    let view: ActivityView

    var body: some View {
        let accent = ActivityPalette.accent(view, scheme: .dark)
        Group {
            switch surface {
            case .lockScreen:
                ActivityCard(view: view)
                    .padding(14)
                    .background(ActivityPalette.panel, in: RoundedRectangle(cornerRadius: 22))
            case .expanded:
                ActivityCard(view: view, expanded: true)
                    .padding(.horizontal, 19)
                    .padding(.top, 21)
                    .padding(.bottom, 14)
                    .background(.black, in: RoundedRectangle(cornerRadius: 34))
                    .environment(\.colorScheme, .dark)
            case .compact, .minimal:
                HStack(spacing: 0) {
                    GlanceView(glance: surface == .compact ? view.leading : view.minimal, accent: accent, stale: false)
                        .padding(.horizontal, 11)
                    if surface == .compact {
                        Spacer(minLength: 48)
                        GlanceView(glance: view.trailing, accent: accent, stale: false).padding(.horizontal, 11)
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
