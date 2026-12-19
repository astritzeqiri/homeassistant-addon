import AppIntents
import SwiftUI
import UIKit

enum ActivityPalette {
    static var panel: Color { Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark ? UIColor(red: 0.08, green: 0.12, blue: 0.12, alpha: 1) : UIColor(red: 0.95, green: 0.97, blue: 0.96, alpha: 1)
    }) }

    static func accent(for kind: ActivityKind, scheme: ColorScheme) -> Color {
        switch (kind, scheme) {
        case (.waste, .dark): Color(red: 1, green: 0.76, blue: 0.38)
        case (.waste, _): Color(red: 0.52, green: 0.30, blue: 0.02)
        case (.printer, .dark): Color(red: 0.73, green: 0.68, blue: 1)
        case (.printer, _): Color(red: 0.39, green: 0.29, blue: 0.68)
        case (.irrigation, .dark): Color(red: 0.37, green: 0.83, blue: 0.98)
        case (.irrigation, _): Color(red: 0.04, green: 0.42, blue: 0.60)
        case (.custom, _): accent(for: CustomActivity.Accent.blue, scheme: scheme)
        }
    }

    static func accent(for payload: ActivityPayload, scheme: ColorScheme) -> Color {
        if case .custom(let activity) = payload { return accent(for: activity.tint, scheme: scheme) }
        return accent(for: payload.kind, scheme: scheme)
    }

    /// Named accents for custom activities, each tuned for contrast in light and dark mode.
    static func accent(for accent: CustomActivity.Accent, scheme: ColorScheme) -> Color {
        let dark = scheme == .dark
        switch accent {
        case .blue: return dark ? Color(red: 0.45, green: 0.70, blue: 1) : Color(red: 0.05, green: 0.36, blue: 0.75)
        case .teal: return dark ? Color(red: 0.35, green: 0.85, blue: 0.83) : Color(red: 0.0, green: 0.42, blue: 0.43)
        case .green: return dark ? Color(red: 0.48, green: 0.90, blue: 0.60) : Color(red: 0.10, green: 0.45, blue: 0.22)
        case .yellow: return dark ? Color(red: 1, green: 0.85, blue: 0.35) : Color(red: 0.50, green: 0.38, blue: 0.0)
        case .orange: return dark ? Color(red: 1, green: 0.66, blue: 0.35) : Color(red: 0.66, green: 0.30, blue: 0.0)
        case .red: return dark ? Color(red: 1, green: 0.55, blue: 0.55) : Color(red: 0.70, green: 0.13, blue: 0.16)
        case .pink: return dark ? Color(red: 1, green: 0.58, blue: 0.78) : Color(red: 0.70, green: 0.12, blue: 0.42)
        case .purple: return dark ? Color(red: 0.78, green: 0.65, blue: 1) : Color(red: 0.45, green: 0.24, blue: 0.72)
        case .indigo: return dark ? Color(red: 0.62, green: 0.65, blue: 1) : Color(red: 0.25, green: 0.27, blue: 0.70)
        case .gray: return dark ? Color(red: 0.75, green: 0.78, blue: 0.80) : Color(red: 0.33, green: 0.36, blue: 0.38)
        }
    }
}

extension CustomActivity {
    /// The symbol to draw. An unknown name falls back to the Home Assistant house.
    static func drawable(_ name: String?) -> String? {
        guard let name, UIImage(systemName: name) != nil else { return nil }
        return name
    }

    var mark: String { Self.drawable(symbol) ?? ActivityKind.custom.symbol }
}

extension ActivityKind {
    var demoURL: URL? { URL(string: "home-live-demo://activity/\(rawValue)") }
    /// Tapping a remote activity opens the app's schedule screen, not the demo.
    var remoteURL: URL? {
        switch self {
        case .waste: URL(string: "home-live://waste")
        case .custom: URL(string: "home-live://custom")
        default: nil
        }
    }
}

extension ActivityPayload {
    var status: String {
        switch self {
        case .waste(let pickup): pickup.prepared ? "Prepared" : "Tomorrow"
        case .printer(let job): job.stage.title
        case .irrigation(let session): session.stage.title
        case .custom(let activity): activity.status ?? ""
        }
    }

    var heading: String {
        if case .custom(let activity) = self { return activity.title }
        return kind.title
    }

    var headingSymbol: String {
        if case .custom(let activity) = self { return activity.mark }
        return kind.symbol
    }

    var actions: [DemoAction] {
        switch self {
        case .waste(let pickup) where !pickup.prepared: [.markOut]
        case .printer(let job) where job.stage == .printing: [.pausePrint]
        case .printer(let job) where job.stage == .paused: [.resumePrint]
        case .irrigation(let session) where session.stage == .watering:
            session.extended ? [.stopWatering] : [.stopWatering, .extendWatering]
        default: []
        }
    }

    var symbol: String {
        switch self {
        case .waste(let pickup) where pickup.prepared: "checkmark.circle.fill"
        case .printer(let job) where job.stage == .paused: "pause.circle.fill"
        case .printer(let job) where job.stage == .failed: "exclamationmark.triangle.fill"
        case .printer(let job) where job.stage == .complete: "checkmark.circle.fill"
        case .irrigation(let session) where session.stage == .paused: "pause.circle.fill"
        case .irrigation(let session) where session.stage == .error: "exclamationmark.triangle.fill"
        case .irrigation(let session) where session.stage == .inactive: "drop.slash"
        case .custom(let activity): activity.mark
        default: kind.symbol
        }
    }
}

struct ActivityMark: View {
    let payload: ActivityPayload
    let stale: Bool
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Image(systemName: stale ? "clock.badge.exclamationmark" : payload.symbol)
            .font(.system(.subheadline, design: .rounded, weight: .semibold))
            .foregroundStyle(ActivityPalette.accent(for: payload, scheme: scheme))
            .accessibilityLabel(payload.heading)
    }
}

struct ActivityGlance: View {
    let payload: ActivityPayload
    let stale: Bool

    var body: some View {
        Group {
            if stale {
                Image(systemName: "clock")
                    .accessibilityLabel("Information is stale")
            } else {
                switch payload {
                case .waste(let pickup):
                    Text(pickup.prepared ? "Ready" : "\(pickup.items.count) out")
                        .accessibilityLabel(pickup.prepared ? "Bins are out" : "\(pickup.items.count) containers for collection")
                case .printer(let job):
                    Text("\(job.progress)%")
                        .accessibilityLabel("\(job.stage.title), \(job.progress) percent")
                case .irrigation(let session):
                    if let countdown = session.countdown {
                        Text(timerInterval: countdown.interval, countsDown: true)
                            .multilineTextAlignment(.trailing)
                            .frame(width: 48, alignment: .trailing)
                            .accessibilityLabel("Watering time remaining")
                    } else {
                        Image(systemName: payload.symbol)
                            .accessibilityLabel(session.stage.title)
                    }
                case .custom(let activity):
                    CustomGlance(activity: activity)
                }
            }
        }
        .font(.system(.caption2, design: .monospaced, weight: .semibold))
        .lineLimit(1)
    }
}

struct ActivityCard: View {
    let payload: ActivityPayload
    let stale: Bool
    var liveDemoID: UUID?
    var showPreviewActions = false
    var expanded = false
    var remoteWasteID: UUID?
    var wasteFeedback: WasteAcknowledgementFeedback?

    @Environment(\.colorScheme) private var scheme

    private var accent: Color { ActivityPalette.accent(for: payload, scheme: scheme) }
    private var statusColor: Color {
        if stale { return ActivityPalette.accent(for: .waste, scheme: scheme) }
        if case .waste(let pickup) = payload, pickup.prepared {
            return scheme == .dark ? Color(red: 0.48, green: 0.90, blue: 0.67) : Color(red: 0.10, green: 0.43, blue: 0.26)
        }
        if payload.symbol == "exclamationmark.triangle.fill" {
            return scheme == .dark ? Color(red: 1, green: 0.61, blue: 0.60) : Color(red: 0.67, green: 0.16, blue: 0.21)
        }
        return accent
    }

    var body: some View {
        VStack(alignment: .leading, spacing: expanded ? 6 : 10) {
            ViewThatFits(in: .horizontal) {
                HStack {
                    heading
                    Spacer(minLength: 4)
                    status
                }
                VStack(alignment: .leading, spacing: 3) {
                    heading
                    status
                }
            }

            switch payload {
            case .waste(let pickup): WasteDetails(pickup: pickup, expanded: expanded)
            case .printer(let job): PrinterDetails(job: job, accent: accent, stale: stale)
            case .irrigation(let session): WateringDetails(session: session, accent: accent, stale: stale)
            case .custom(let activity): CustomDetails(activity: activity, accent: accent, stale: stale, expanded: expanded)
            }

            if let liveDemoID {
                controls(for: liveDemoID)
            } else if showPreviewActions {
                controls(for: nil)
            } else if let remoteWasteID, case .waste(let pickup) = payload,
                      pickup.acknowledgementInstallationID != nil {
                wasteControls(for: remoteWasteID, pickup: pickup)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var heading: some View {
        Label(payload.heading, systemImage: payload.headingSymbol)
            .font(.caption.weight(.semibold))
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: true, vertical: false)
    }

    @ViewBuilder private var status: some View {
        let text = payload.status
        if stale || !text.isEmpty {
            Text(stale ? (text.isEmpty ? "Stale" : "Stale · \(text)") : text)
                .font(.caption.weight(.semibold))
                .foregroundStyle(statusColor)
        }
    }

    private func controls(for lifecycleID: UUID?) -> some View {
        ActivityControls(kind: payload.kind, actions: stale ? [] : payload.actions, lifecycleID: lifecycleID, accent: accent)
    }

    @ViewBuilder private func wasteControls(for lifecycleID: UUID, pickup: WastePickup) -> some View {
        if !stale && !pickup.prepared {
            if let wasteFeedback {
                Text(wasteFeedback.message)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if wasteFeedback != .closed && wasteFeedback != .changed {
                Button(intent: WasteAcknowledgementIntent(lifecycleID: lifecycleID, kinds: pickup.items)) {
                    Label("Bins are out", systemImage: "checkmark")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .tint(accent)
            }
        }
    }
}

private struct ActivityControls: View {
    let kind: ActivityKind
    let actions: [DemoAction]
    let lifecycleID: UUID?
    let accent: Color

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 6) { items }
                .fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading, spacing: 4) { items }
        }
        .buttonStyle(ActivityButtonStyle(accent: accent))
    }

    @ViewBuilder private var items: some View {
        ForEach(actions, id: \.self) { action in
            if let lifecycleID {
                Button(intent: DemoActivityIntent(lifecycleID: lifecycleID, action: action)) { Text(action.title) }
            } else {
                Text(action.title)
                    .modifier(ActivityButtonLabel(accent: accent))
            }
        }
        if let url = kind.demoURL {
            if lifecycleID != nil {
                Link(destination: url) { Label("Open", systemImage: "arrow.up.right").modifier(ActivityButtonLabel(accent: accent)) }
            } else {
                Label("Open", systemImage: "arrow.up.right").modifier(ActivityButtonLabel(accent: accent))
            }
        }
    }
}

private struct ActivityButtonLabel: ViewModifier {
    let accent: Color

    func body(content: Content) -> some View {
        content.font(.caption.weight(.semibold))
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .foregroundStyle(accent)
            .background(accent.opacity(0.13), in: Capsule())
    }
}

private struct ActivityButtonStyle: ButtonStyle {
    let accent: Color

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .modifier(ActivityButtonLabel(accent: accent))
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}

private struct WasteDetails: View {
    let pickup: WastePickup
    let expanded: Bool
    @Environment(\.dynamicTypeSize) private var dynamicType

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            let layout = dynamicType.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(alignment: .top, spacing: 10))
            layout {
                ForEach(Array(pickup.items.prefix(2)), id: \.self) { kind in
                    HStack(spacing: 5) {
                        image(for: kind)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(kind.english).font(.subheadline.weight(.semibold))
                            Text(kind.slovenian).font(.caption2)
                            if !expanded && !dynamicType.isAccessibilitySize {
                                Text(pickup.container(for: kind)).font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                        .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: pickup.items.count > 1 ? .infinity : nil, alignment: .leading)
                    .accessibilityElement(children: .combine)
                }
            }
            Text(instructions)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(2)
        }
    }

    private var instructions: String {
        let extras = pickup.items.count - 2
        let ready = pickup.prepared ? "Bins are out" : "Put out tonight · Ready by \(pickup.readyBy.formatted(.dateTime.hour().minute()))"
        return extras > 0 ? "\(ready) · +\(extras) more" : ready
    }

    @ViewBuilder private func image(for kind: WasteKind) -> some View {
        let size: CGFloat = expanded ? 32 : 40
        Group {
            if let name = pickup.assetName(for: kind), let image = UIImage(named: name) {
                Image(uiImage: image).resizable().scaledToFit()
            } else {
                Image(systemName: kind == .packaging && pickup.packaging == .bag ? "bag.fill" : "trash.fill")
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width: size * 0.8, height: size)
        .accessibilityHidden(true)
    }
}

private struct PrinterDetails: View {
    let job: PrintJob
    let accent: Color
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(job.visibleJobName ?? "Print job").font(.subheadline.weight(.semibold)).lineLimit(1)
                Spacer(minLength: 0)
                Text("\(job.progress)%").font(.system(.subheadline, design: .monospaced, weight: .semibold))
                    .accessibilityLabel("\(job.progress) percent complete")
            }
            ProgressView(value: Double(job.progress), total: 100)
                .tint(accent)
                .accessibilityHidden(true)
            if !stale {
                if let countdown = job.countdown {
                    Text("Estimated finish \(countdown.end.formatted(.dateTime.hour().minute()))")
                        .font(.caption2).foregroundStyle(.secondary)
                } else if let seconds = job.pausedSeconds {
                    Text("\((seconds + 59) / 60) min remaining").font(.caption2).foregroundStyle(.secondary)
                }
            }
        }
    }
}

private struct WateringDetails: View {
    let session: WateringSession
    let accent: Color
    let stale: Bool

    var body: some View {
        HStack(spacing: 9) {
            Image(systemName: "drop.fill")
                .font(.title3)
                .foregroundStyle(accent)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(session.zone).font(.subheadline.weight(.semibold))
                if !stale, let countdown = session.countdown {
                    Text("Ends \(countdown.end.formatted(.dateTime.hour().minute()))").font(.caption2).foregroundStyle(.secondary)
                } else if !stale, let seconds = session.pausedSeconds {
                    Text("\((seconds + 59) / 60) min remaining").font(.caption2).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 4)
            if !stale, let countdown = session.countdown {
                Text(timerInterval: countdown.interval, countsDown: true)
                    .font(.system(.subheadline, design: .monospaced, weight: .semibold))
                    .monospacedDigit()
                    .multilineTextAlignment(.trailing)
                    .frame(width: 74, alignment: .trailing)
                    .accessibilityLabel("Time remaining")
            }
        }
    }
}

/// The Dynamic Island's trailing text: the compact text, then progress, then the timer.
private struct CustomGlance: View {
    let activity: CustomActivity

    var body: some View {
        if let compact = activity.compact {
            Text(compact)
        } else if let fraction = activity.fraction {
            Text(fraction, format: .percent.precision(.fractionLength(0)))
                .accessibilityLabel("\(Int((fraction * 100).rounded())) percent")
        } else if let timer = activity.timer {
            CustomTimerText(timer: timer)
                .multilineTextAlignment(.trailing)
                .frame(width: 48, alignment: .trailing)
        } else {
            Image(systemName: activity.mark)
                .accessibilityLabel(activity.title)
        }
    }
}

private struct CustomTimerText: View {
    let timer: CustomActivity.Timer

    var body: some View {
        if let start = timer.start, timer.down, start <= timer.end {
            Text(timerInterval: start...timer.end, countsDown: true)
        } else {
            Text(timer.origin, style: .timer)
        }
    }
}

/// The blocks below the heading. Each style leads with one block, and the rest
/// of the content fills in around it.
private struct CustomDetails: View {
    let activity: CustomActivity
    let accent: Color
    let stale: Bool
    let expanded: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            switch activity.layout {
            case .progress: progress
            case .timer: timer
            case .list: list
            case .standard: standard
            }
        }
    }

    @ViewBuilder private var subtitle: some View {
        if let subtitle = activity.subtitle {
            Text(subtitle).font(.subheadline.weight(.semibold)).lineLimit(2)
        }
    }

    @ViewBuilder private var timerLine: some View {
        if !stale, let timer = activity.timer {
            HStack(spacing: 4) {
                Text(timer.down ? "Ends \(timer.end.formatted(.dateTime.hour().minute()))" : "Running")
                Spacer(minLength: 4)
                CustomTimerText(timer: timer)
                    .monospacedDigit()
                    .multilineTextAlignment(.trailing)
                    .frame(width: 74, alignment: .trailing)
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
        }
    }

    /// Up to two rows on one line, for styles where rows are secondary.
    @ViewBuilder private var rowSummary: some View {
        let rows = activity.visibleRows.prefix(expanded ? 1 : 2)
        if !rows.isEmpty {
            Text(rows.map { "\($0.label) \($0.value)" }.joined(separator: " · "))
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
    }

    private var standard: some View {
        VStack(alignment: .leading, spacing: 5) {
            subtitle
            timerLine
            rowSummary
        }
    }

    private var progress: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                if let subtitle = activity.subtitle {
                    Text(subtitle).font(.subheadline.weight(.semibold)).lineLimit(1)
                }
                Spacer(minLength: 0)
                if let fraction = activity.fraction {
                    Text(fraction, format: .percent.precision(.fractionLength(0)))
                        .font(.system(.subheadline, design: .monospaced, weight: .semibold))
                }
            }
            ProgressView(value: activity.fraction ?? 0)
                .tint(accent)
                .accessibilityHidden(true)
            timerLine
            if !expanded { rowSummary }
        }
    }

    private var timer: some View {
        HStack(alignment: .center, spacing: 9) {
            Image(systemName: activity.mark)
                .font(.title3)
                .foregroundStyle(accent)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                subtitle
                if let timer = activity.timer, timer.down {
                    Text("Ends \(timer.end.formatted(.dateTime.hour().minute()))").font(.caption2).foregroundStyle(.secondary)
                }
                if !expanded { rowSummary }
            }
            Spacer(minLength: 4)
            if !stale, let timer = activity.timer {
                CustomTimerText(timer: timer)
                    .font(.system(.title3, design: .monospaced, weight: .semibold))
                    .monospacedDigit()
                    .multilineTextAlignment(.trailing)
                    .frame(width: 96, alignment: .trailing)
                    .accessibilityLabel(timer.down ? "Time remaining" : "Time elapsed")
            }
        }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 4) {
            subtitle
            ForEach(Array(activity.visibleRows.prefix(expanded ? 3 : 4).enumerated()), id: \.offset) { _, row in
                HStack(spacing: 6) {
                    if let symbol = CustomActivity.drawable(row.symbol) {
                        Image(systemName: symbol)
                            .foregroundStyle(accent)
                            .frame(width: 18)
                            .accessibilityHidden(true)
                    }
                    Text(row.label).foregroundStyle(.secondary)
                    Spacer(minLength: 6)
                    Text(row.value).fontWeight(.semibold)
                }
                .font(.caption)
                .lineLimit(1)
                .accessibilityElement(children: .combine)
            }
        }
    }
}
