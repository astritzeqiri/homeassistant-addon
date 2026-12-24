import AppIntents
import SwiftUI
import UIKit

/// Draws any `ActivityView` that Home Assistant sends. Nothing here knows what an activity is about.
enum ActivityPalette {
    static func panel(_ scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(red: 0.08, green: 0.11, blue: 0.13) : Color(red: 0.95, green: 0.96, blue: 0.97)
    }

    static var panel: Color { Color(uiColor: UIColor { traits in
        traits.userInterfaceStyle == .dark ? UIColor(red: 0.08, green: 0.11, blue: 0.13, alpha: 1) : UIColor(red: 0.95, green: 0.96, blue: 0.97, alpha: 1)
    }) }

    /// A named colour tuned for contrast in light and dark mode, a #RRGGBB colour, or nil for the default.
    static func color(_ name: String?, scheme: ColorScheme) -> Color? {
        guard let name else { return nil }
        let dark = scheme == .dark
        switch name {
        case "blue": return dark ? Color(red: 0.45, green: 0.70, blue: 1) : Color(red: 0.05, green: 0.36, blue: 0.75)
        case "teal": return dark ? Color(red: 0.35, green: 0.85, blue: 0.83) : Color(red: 0.0, green: 0.42, blue: 0.43)
        case "green": return dark ? Color(red: 0.48, green: 0.90, blue: 0.60) : Color(red: 0.10, green: 0.45, blue: 0.22)
        case "yellow": return dark ? Color(red: 1, green: 0.85, blue: 0.35) : Color(red: 0.50, green: 0.38, blue: 0.0)
        case "orange": return dark ? Color(red: 1, green: 0.66, blue: 0.35) : Color(red: 0.66, green: 0.30, blue: 0.0)
        case "red": return dark ? Color(red: 1, green: 0.55, blue: 0.55) : Color(red: 0.70, green: 0.13, blue: 0.16)
        case "pink": return dark ? Color(red: 1, green: 0.58, blue: 0.78) : Color(red: 0.70, green: 0.12, blue: 0.42)
        case "purple": return dark ? Color(red: 0.78, green: 0.65, blue: 1) : Color(red: 0.45, green: 0.24, blue: 0.72)
        case "indigo": return dark ? Color(red: 0.62, green: 0.65, blue: 1) : Color(red: 0.25, green: 0.27, blue: 0.70)
        case "gray": return dark ? Color(red: 0.75, green: 0.78, blue: 0.80) : Color(red: 0.33, green: 0.36, blue: 0.38)
        case "brown": return dark ? Color(red: 0.85, green: 0.66, blue: 0.48) : Color(red: 0.45, green: 0.29, blue: 0.14)
        case "black": return dark ? Color(red: 0.55, green: 0.58, blue: 0.62) : Color(red: 0.12, green: 0.13, blue: 0.15)
        case "white": return dark ? Color(red: 0.96, green: 0.97, blue: 0.98) : Color(red: 0.55, green: 0.58, blue: 0.62)
        case "primary": return .primary
        case "secondary": return .secondary
        default: return hex(name)
        }
    }

    static func hex(_ value: String) -> Color? {
        guard value.count == 7, value.first == "#", let number = UInt32(value.dropFirst(), radix: 16) else { return nil }
        return Color(red: Double((number >> 16) & 0xFF) / 255, green: Double((number >> 8) & 0xFF) / 255,
                     blue: Double(number & 0xFF) / 255)
    }

    static func accent(_ view: ActivityView, scheme: ColorScheme) -> Color {
        color(view.accent, scheme: scheme) ?? color("blue", scheme: scheme)!
    }

    /// An SF Symbol this iPhone can draw, or nil for a name it does not have.
    static func drawable(_ name: String?) -> String? {
        guard let name, UIImage(systemName: name) != nil else { return nil }
        return name
    }

    static func foreground(on background: Color, scheme: ColorScheme) -> Color {
        let color = UIColor(background).resolvedColor(with: UITraitCollection(userInterfaceStyle: scheme == .dark ? .dark : .light))
        var red: CGFloat = 0, green: CGFloat = 0, blue: CGFloat = 0, alpha: CGFloat = 0
        guard color.getRed(&red, green: &green, blue: &blue, alpha: &alpha) else { return .white }
        func linear(_ component: CGFloat) -> Double {
            let value = Double(component)
            return value <= 0.04045 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
        }
        let luminance = 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)
        return luminance > 0.179 ? .black : .white
    }
}

extension ActivityView {
    var header: ActivityBlock.Header? {
        blocks.lazy.compactMap { if case .header(let header) = $0 { header } else { nil } }.first
    }

    var title: String {
        header?.title ?? blocks.lazy.compactMap { if case .text(let text) = $0 { text.text } else { nil } }.first ?? "Home Assistant"
    }

    var firstProgress: Double? {
        blocks.lazy.compactMap { if case .progress(let block) = $0 { block.fraction } else { nil } }.first
    }

    var firstTimer: ActivityTimer? {
        blocks.lazy.compactMap { if case .timer(let block) = $0 { block.timer } else { nil } }.first
    }

    /// The Dynamic Island's leading glance: the one Home Assistant chose, or the header symbol.
    var leading: Glance {
        compact?.leading ?? Glance(symbol: ActivityPalette.drawable(header?.symbol) ?? "house.fill")
    }

    /// The trailing glance: the one Home Assistant chose, or the first timer, progress or status.
    var trailing: Glance? {
        if let chosen = compact?.trailing { return chosen }
        if let timer = firstTimer { return Glance(timer: timer) }
        if let progress = firstProgress { return Glance(progress: progress) }
        return header?.status.map { Glance(text: String($0.prefix(8))) }
    }

    var minimal: Glance { compact?.minimal ?? leading }

    /// What the Apple Watch and CarPlay card shows. `smallSummary` in dashboard.js uses the same rules.
    struct Small: Equatable {
        var symbol: String?
        var title: String
        var status: String?
        var detail: String?
        var color: String?
        var progress: ActivityBlock.ProgressBlock?
        var timer: ActivityBlock.TimerBlock?
    }

    var small: Small {
        let blocks = blocks.flatMap { block in
            if case .columns(let columns) = block { columns.items } else { [block] }
        }
        func first<T>(_ pick: (ActivityBlock) -> T?) -> T? { blocks.lazy.compactMap(pick).first }
        let header = first { if case .header(let value) = $0 { value } else { nil } }
        let text = first { if case .text(let value) = $0 { value.text } else { nil } }
        let progress = first { if case .progress(let value) = $0 { value } else { nil } }
        let timer = first { if case .timer(let value) = $0 { value } else { nil } }
        let row = first { if case .rows(let value) = $0 { value.items.first } else { nil } }
        let tile = first { if case .tiles(let value) = $0 { value.items.first } else { nil } }
        let detail = header?.subtitle ?? (header?.title == nil ? nil : text) ?? row.map { "\($0.label) \($0.value)" }
            ?? tile.map { [$0.title, $0.subtitle].compactMap { $0 }.joined(separator: " · ") }
        return Small(symbol: header?.symbol, title: header?.title ?? text ?? "Home Assistant", status: header?.status,
                     detail: progress == nil && timer == nil ? detail : nil, color: header?.color,
                     progress: progress, timer: timer)
    }
}

// MARK: - Dynamic Island

struct GlanceView: View {
    let glance: ActivityView.Glance?
    let accent: Color
    let stale: Bool
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        Group {
            if stale {
                Image(systemName: "clock").accessibilityLabel("Information is stale")
            } else if let glance {
                let tint = ActivityPalette.color(glance.color, scheme: scheme) ?? accent
                if let text = glance.text {
                    Text(text).foregroundStyle(tint)
                } else if let progress = glance.progress {
                    Gauge(value: min(max(progress, 0), 1)) { EmptyView() }
                        .gaugeStyle(.accessoryCircularCapacity)
                        .tint(tint)
                        .scaleEffect(0.42)
                        .frame(width: 22, height: 22)
                        .accessibilityLabel("\(Int((progress * 100).rounded())) percent")
                } else if let timer = glance.timer {
                    TimerText(timer: timer)
                        .foregroundStyle(tint)
                        .multilineTextAlignment(.trailing)
                        .frame(width: 48, alignment: .trailing)
                } else {
                    Image(systemName: ActivityPalette.drawable(glance.symbol) ?? "house.fill")
                        .foregroundStyle(tint)
                }
            }
        }
        .font(.system(.caption2, design: .rounded, weight: .semibold))
        .monospacedDigit()
        .lineLimit(1)
    }
}

struct TimerText: View {
    let timer: ActivityTimer

    var body: some View {
        if timer.countsUp {
            Text(timer.start ?? timer.end, style: .timer)
        } else if let start = timer.start, start <= timer.end {
            Text(timerInterval: start...timer.end, countsDown: true)
        } else {
            Text(timerInterval: Date.now...max(Date.now, timer.end), countsDown: true)
        }
    }
}

// MARK: - Apple Watch and CarPlay

/// The card in the Smart Stack of a paired Apple Watch and on the CarPlay Dashboard. It is about half as
/// tall as the Lock Screen card, so it shows the title, status and progress. Buttons stay on the iPhone.
struct SmallActivityCard: View {
    let view: ActivityView
    var stale = false
    @Environment(\.colorScheme) private var scheme

    /// The smallest size both places use, on a 40 mm Apple Watch, and the inset inside it.
    static let size = CGSize(width: 152, height: 70)
    static let insets = EdgeInsets(top: 6, leading: 10, bottom: 6, trailing: 10)

    var body: some View {
        let small = view.small
        let accent = ActivityPalette.accent(view, scheme: scheme)
        let tint = ActivityPalette.color(small.color, scheme: scheme) ?? accent
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 5) {
                if let symbol = small.symbol {
                    Image(systemName: ActivityPalette.drawable(symbol) ?? "house.fill")
                        .font(.caption.weight(.semibold)).foregroundStyle(tint).accessibilityHidden(true)
                }
                Text(small.title).font(.footnote.weight(.semibold))
            }
            if stale || small.status != nil || (small.progress != nil && small.timer != nil) {
                HStack(spacing: 5) {
                    Text(stale ? "Not updated recently" : small.status ?? "").foregroundStyle(stale ? .secondary : tint)
                    Spacer(minLength: 0)
                    if !stale, small.progress != nil, let timer = small.timer { countdown(timer, accent: accent) }
                }
                .font(.caption2.weight(.semibold))
            }
            if let progress = small.progress {
                HStack(spacing: 5) {
                    ProgressView(value: progress.fraction)
                        .tint(ActivityPalette.color(progress.color, scheme: scheme) ?? accent)
                        .accessibilityLabel(progress.label ?? "Progress")
                    Text(progress.text ?? "\(Int((progress.fraction * 100).rounded()))%").fixedSize()
                }
                .font(.caption2.weight(.semibold).monospacedDigit())
            } else if let timer = small.timer {
                if !stale { countdown(timer, accent: accent).font(.caption.weight(.semibold)) }
            } else if let detail = small.detail {
                Text(detail).font(.caption2).foregroundStyle(.secondary)
            }
        }
        .lineLimit(1)
        // The card cannot grow, so very large text is held to what still fits.
        .dynamicTypeSize(...DynamicTypeSize.large)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func countdown(_ timer: ActivityBlock.TimerBlock, accent: Color) -> some View {
        TimerText(timer: timer.timer)
            .monospacedDigit()
            .foregroundStyle(ActivityPalette.color(timer.color, scheme: scheme) ?? accent)
            .multilineTextAlignment(small ? .trailing : .leading)
            .frame(maxWidth: 62, alignment: small ? .trailing : .leading)
    }

    /// Beside the status the countdown sits on the right; alone it starts at the left.
    private var small: Bool { view.small.progress != nil }
}

// MARK: - Lock Screen and expanded

/// The blocks of an activity, top to bottom.
struct ActivityCard: View {
    let view: ActivityView
    var stale = false
    /// The activity the buttons act on. Without one, buttons are drawn but do nothing (previews).
    var lifecycleID: UUID?
    var pressed: String?
    var feedback: String?
    var expanded = false
    var installationID: String?

    var body: some View {
        // Every layout must respect iOS's 160 pt limit, including activities without tiles.
        // The Lock Screen wrapper adds 14 pt per side; the Island has its own insets.
        FirstFitLayout(limit: expanded ? 125 : 132) {
            // Tight text tries larger tile pictures before the last-resort layout shrinks them.
            ForEach(Array(Self.layouts.enumerated()), id: \.offset) { _, layout in
                content(density: layout.density, roomyArt: layout.roomyArt)
                    .frame(minWidth: 0, minHeight: 0, alignment: .topLeading)
                    .clipped()
            }
        }
        // VoiceOver reads one full layout, not the hidden ones.
        .accessibilityRepresentation { content(density: 0) }
        .frame(maxWidth: .infinity, alignment: .leading)
        .environment(\.activityImageInstallation, installationID)
    }

    /// The layouts tried in order; the dashboard preview uses the same sequence.
    static let layouts: [(density: Int, roomyArt: Bool)] = [(0, false), (1, false), (2, true), (2, false)]

    func content(density: Int, roomyArt: Bool = false) -> some View {
        ActivityCardContent(view: view, stale: stale, lifecycleID: lifecycleID, pressed: pressed,
                            feedback: feedback, expanded: expanded, density: density)
            .environment(\.activityRoomyArt, roomyArt)
    }
}

private struct ActivityCardContent: View {
    let view: ActivityView
    let stale: Bool
    let lifecycleID: UUID?
    let pressed: String?
    let feedback: String?
    let expanded: Bool
    let density: Int
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let accent = ActivityPalette.accent(view, scheme: scheme)
        VStack(alignment: .leading, spacing: density == 0 ? (expanded ? 6 : 9) : density == 1 ? 6 : 2) {
            if density == 2, stale || feedback != nil {
                Text([stale ? "Not updated recently" : nil, feedback].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption2.weight(.semibold)).foregroundStyle(.secondary).lineLimit(1)
            } else if stale {
                Label("Not updated recently", systemImage: "clock.badge.exclamationmark")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            ForEach(Array(view.blocks.prefix(8).enumerated()), id: \.offset) { index, block in
                if density > 0, case .progress = block,
                   index + 1 < min(view.blocks.count, 8), case .timer = view.blocks[index + 1] {
                    // A progress bar and countdown describe the same work; share a row when space is tight.
                    HStack(spacing: 10) {
                        BlockView(block: block, accent: accent, stale: stale, lifecycleID: lifecycleID, pressed: pressed)
                        BlockView(block: view.blocks[index + 1], accent: accent, stale: stale,
                                  lifecycleID: lifecycleID, pressed: pressed)
                            .frame(width: 90)
                    }
                } else if density > 0, index > 0, case .timer = block, case .progress = view.blocks[index - 1] {
                    // Already rendered beside the preceding progress block.
                } else {
                    BlockView(block: block, accent: accent, stale: stale, lifecycleID: lifecycleID, pressed: pressed)
                }
            }
            if density != 2, let feedback {
                Text(feedback).font(.caption2).foregroundStyle(.secondary).lineLimit(density == 0 ? 2 : 1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // The last-resort layout caps text growth so the largest sizes still fit in 160 pt.
        .dynamicTypeSize(...(density == 2 ? DynamicTypeSize.xxLarge : .accessibility5))
        .environment(\.activityDensity, density)
        .environment(\.activityExpanded, expanded)
    }
}

/// Shows the first child whose natural height fits within `limit` (else the last), at exactly that height.
/// Unlike ViewThatFits it neither fills spare height nor rejects a layout over sub-pixel rounding.
/// The other children get a zero size and are clipped away.
private struct FirstFitLayout: Layout {
    let limit: CGFloat

    private func choice(width: CGFloat?, subviews: Subviews) -> (index: Int, size: CGSize) {
        var last = (index: 0, size: CGSize.zero)
        for (index, subview) in subviews.enumerated() {
            let size = subview.sizeThatFits(.init(width: width, height: nil))
            last = (index, size)
            if size.height <= limit + 0.5 { break }
        }
        return (last.index, CGSize(width: last.size.width, height: min(last.size.height, limit)))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        choice(width: proposal.width, subviews: subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let chosen = choice(width: bounds.width, subviews: subviews)
        for (index, subview) in subviews.enumerated() {
            subview.place(at: bounds.origin, proposal: index == chosen.index
                ? .init(width: bounds.width, height: chosen.size.height) : .zero)
        }
    }
}

private struct ActivityDensityKey: EnvironmentKey {
    static let defaultValue = 0
}

private struct ActivityExpandedKey: EnvironmentKey {
    static let defaultValue = false
}

private struct ActivityRoomyArtKey: EnvironmentKey {
    static let defaultValue = false
}

private extension EnvironmentValues {
    var activityExpanded: Bool {
        get { self[ActivityExpandedKey.self] }
        set { self[ActivityExpandedKey.self] = newValue }
    }

    var activityDensity: Int {
        get { self[ActivityDensityKey.self] }
        set { self[ActivityDensityKey.self] = newValue }
    }

    /// Tight layout with 28 pt tile pictures instead of 14 pt.
    var activityRoomyArt: Bool {
        get { self[ActivityRoomyArtKey.self] }
        set { self[ActivityRoomyArtKey.self] = newValue }
    }
}

struct BlockView: View {
    let block: ActivityBlock
    let accent: Color
    let stale: Bool
    let lifecycleID: UUID?
    let pressed: String?
    @Environment(\.colorScheme) private var scheme

    private func tint(_ name: String?) -> Color { ActivityPalette.color(name, scheme: scheme) ?? accent }

    var body: some View {
        switch block {
        case .header(let header): HeaderView(header: header, tint: tint(header.color))
        case .text(let text): TextView(block: text, color: ActivityPalette.color(text.color, scheme: scheme))
        case .progress(let progress): ProgressBlockView(block: progress, tint: tint(progress.color))
        case .timer(let timer): TimerBlockView(block: timer, tint: tint(timer.color), stale: stale)
        case .rows(let rows): RowsView(rows: rows.items, accent: accent)
        case .tiles(let tiles): TilesView(tiles: tiles.items, accent: accent)
        case .buttons(let buttons):
            ButtonsView(buttons: buttons.items, accent: accent, lifecycleID: stale ? nil : lifecycleID, pressed: pressed)
        case .columns(let columns):
            HStack(alignment: .top, spacing: 12) {
                ForEach(Array(columns.items.enumerated()), id: \.offset) { _, item in
                    BlockView(block: item, accent: accent, stale: stale, lifecycleID: lifecycleID, pressed: pressed)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        case .divider: Divider()
        case .unknown: EmptyView()
        }
    }
}

private struct HeaderView: View {
    let header: ActivityBlock.Header
    let tint: Color
    @Environment(\.activityDensity) private var density

    private var iconSize: CGFloat { density == 0 ? 30 : density == 1 ? 26 : 20 }

    var body: some View {
        HStack(alignment: .center, spacing: 9) {
            if let symbol = header.symbol {
                Image(systemName: ActivityPalette.drawable(symbol) ?? "house.fill")
                    .font(.system(density == 0 ? .title3 : density == 1 ? .subheadline : .caption, weight: .semibold))
                    .foregroundStyle(tint)
                    .frame(width: iconSize, height: iconSize)
                    .background(tint.opacity(0.16), in: RoundedRectangle(cornerRadius: 8))
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 1) {
                if let title = header.title {
                    Text(title).font(density < 2 ? .headline : .caption.weight(.semibold)).lineLimit(1)
                }
                if density == 0, let subtitle = header.subtitle {
                    Text(subtitle).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
            }
            Spacer(minLength: 4)
            if let status = header.status {
                Text(status).font(.caption.weight(.semibold)).foregroundStyle(tint).lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel([header.title, header.subtitle, header.status].compactMap { $0 }.joined(separator: ", "))
    }
}

private struct TextView: View {
    let block: ActivityBlock.TextBlock
    let color: Color?
    @Environment(\.activityDensity) private var density

    private var font: Font {
        switch block.style {
        case "title": .title3.weight(.bold)
        case "headline": .headline
        case "caption": density == 0 ? .caption : .caption2
        default: density == 2 ? .caption2 : .subheadline
        }
    }

    private var alignment: (TextAlignment, Alignment) {
        switch block.align {
        case "center": (.center, .center)
        case "trailing": (.trailing, .trailing)
        default: (.leading, .leading)
        }
    }

    var body: some View {
        Text(block.text)
            .font(font)
            .foregroundStyle(color ?? (block.style == "caption" ? .secondary : .primary))
            .multilineTextAlignment(alignment.0)
            .frame(maxWidth: .infinity, alignment: alignment.1)
            .lineLimit(density == 2 ? 1 : 3)
    }
}

private struct ProgressBlockView: View {
    let block: ActivityBlock.ProgressBlock
    let tint: Color
    @Environment(\.activityDensity) private var density

    private var caption: String { block.text ?? "\(Int((block.fraction * 100).rounded()))%" }

    var body: some View {
        if density > 0 {
            HStack(spacing: 6) {
                if let label = block.label {
                    Text(label).foregroundStyle(.secondary).lineLimit(1)
                }
                ProgressView(value: block.fraction).tint(tint)
                    .accessibilityLabel(block.label ?? "Progress")
                    .accessibilityValue(caption)
                Text(caption).fontWeight(.semibold).monospacedDigit().fixedSize()
            }
            .font(.caption2)
        } else if block.style == "ring" {
            HStack(spacing: 10) {
                Gauge(value: block.fraction) { EmptyView() } currentValueLabel: {
                    Text(caption).font(.caption2.weight(.semibold))
                }
                .gaugeStyle(.accessoryCircularCapacity)
                .tint(tint)
                .scaleEffect(0.8)
                .frame(width: 46, height: 46)
                if let label = block.label {
                    Text(label).font(.caption).foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                if block.label != nil || block.text != nil {
                    HStack {
                        Text(block.label ?? "").foregroundStyle(.secondary)
                        Spacer(minLength: 4)
                        Text(caption).fontWeight(.semibold).monospacedDigit()
                    }
                    .font(.caption)
                }
                ProgressView(value: block.fraction)
                    .tint(tint)
                    .accessibilityLabel(block.label ?? "Progress")
                    .accessibilityValue(caption)
            }
        }
    }
}

private struct TimerBlockView: View {
    let block: ActivityBlock.TimerBlock
    let tint: Color
    let stale: Bool
    @Environment(\.activityDensity) private var density

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            if let label = block.label {
                Text(label).font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 4)
            if !stale {
                TimerText(timer: block.timer)
                    .font(.system(density == 0 ? .title3 : .caption2, design: .rounded, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(tint)
                    .multilineTextAlignment(.trailing)
                    .frame(maxWidth: 110, alignment: .trailing)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct RowsView: View {
    let rows: [ActivityBlock.Row]
    let accent: Color
    @Environment(\.colorScheme) private var scheme
    @Environment(\.activityDensity) private var density

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack(spacing: 6) {
                    if let symbol = ActivityPalette.drawable(row.symbol) {
                        Image(systemName: symbol)
                            .foregroundStyle(ActivityPalette.color(row.color, scheme: scheme) ?? accent)
                            .frame(width: 18)
                            .accessibilityHidden(true)
                    }
                    Text(row.label).foregroundStyle(.secondary)
                    Spacer(minLength: 6)
                    Text(row.value).fontWeight(.semibold)
                        .foregroundStyle(row.symbol == nil ? (ActivityPalette.color(row.color, scheme: scheme) ?? .primary) : .primary)
                }
                .font(density == 2 ? .caption2 : .caption)
                .lineLimit(1)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

private struct TilesView: View {
    let tiles: [ActivityBlock.Tile]
    let accent: Color
    @Environment(\.colorScheme) private var scheme
    @Environment(\.activityImageInstallation) private var installation
    @Environment(\.activityDensity) private var density

    @Environment(\.activityExpanded) private var expanded
    @Environment(\.activityRoomyArt) private var roomyArt

    private var imageHeight: CGFloat { density == 0 ? 44 : density == 1 ? (expanded ? 30 : 34) : roomyArt ? 28 : 14 }

    var body: some View {
        HStack(alignment: .top, spacing: 6) {
            ForEach(Array(tiles.enumerated()), id: \.offset) { _, tile in
                let tint = ActivityPalette.color(tile.color, scheme: scheme) ?? accent
                Group {
                    if wide {
                        HStack(spacing: 8) {
                            artwork(tile, tint: tint).frame(width: imageHeight * 1.2)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(tile.title).font(.subheadline.weight(.semibold)).lineLimit(1)
                                if let subtitle = tile.subtitle, density < 2 {
                                    Text(subtitle).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                }
                            }
                            .minimumScaleFactor(0.8)
                            Spacer(minLength: 0)
                        }
                    } else {
                        stacked(tile, tint: tint)
                    }
                }
                .padding(.horizontal, density == 0 ? 8 : density == 1 ? 6 : 3)
                .padding(.vertical, density == 0 ? 8 : density == 1 ? 5 : 2)
                .frame(maxWidth: .infinity)
                .background(tint.opacity(0.13), in: RoundedRectangle(cornerRadius: 10))
                .accessibilityElement(children: .combine)
                .accessibilityLabel([tile.title, tile.subtitle].compactMap { $0 }.joined(separator: ", "))
            }
        }
    }

    /// One or two tiles in a compact card are wide enough to put the picture beside the text.
    private var wide: Bool { density > 0 && tiles.count <= 2 }

    @ViewBuilder private func artwork(_ tile: ActivityBlock.Tile, tint: Color) -> some View {
        if let image = ActivityImages.image(tile.image, installation: installation) {
            Image(uiImage: image).resizable().scaledToFit()
                .frame(maxWidth: .infinity).frame(height: imageHeight)
                .accessibilityHidden(true)
        } else {
            Image(systemName: ActivityPalette.drawable(tile.symbol) ?? "circle.fill")
                .font(.system(.subheadline, weight: .semibold))
                .foregroundStyle(tint)
                .frame(height: tiles.contains(where: { $0.image != nil }) ? imageHeight : nil)
                .accessibilityHidden(true)
        }
    }

    private func stacked(_ tile: ActivityBlock.Tile, tint: Color) -> some View {
        VStack(alignment: .center, spacing: density == 0 ? 3 : 2) {
            artwork(tile, tint: tint)
            Text(tile.title).font(density < 2 ? .caption.weight(.semibold) : .caption2.weight(.semibold))
                .lineLimit(density == 0 ? 2 : 1, reservesSpace: density == 0)
                .multilineTextAlignment(.center)
                .minimumScaleFactor(0.75)
            if density == 0 {
                if let subtitle = tile.subtitle {
                    Text(subtitle).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                } else {
                    Text(" ").font(.caption2).accessibilityHidden(true)
                }
            }
        }
    }
}

private struct ButtonsView: View {
    let buttons: [ActivityBlock.Button]
    let accent: Color
    let lifecycleID: UUID?
    let pressed: String?
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        HStack(spacing: 6) {
            ForEach(buttons, id: \.id) { button in
                let tint = button.style == "destructive"
                    ? ActivityPalette.color("red", scheme: scheme)!
                    : ActivityPalette.color(button.color, scheme: scheme) ?? accent
                let label = ButtonLabel(button: button, tint: tint, busy: pressed == button.id)
                if let lifecycleID, pressed == nil {
                    Button(intent: ActivityButtonIntent(lifecycleID: lifecycleID, buttonID: button.id)) { label }
                        .buttonStyle(.plain)
                } else {
                    label.opacity(pressed == nil || pressed == button.id ? 1 : 0.5)
                }
            }
        }
    }
}

private struct ButtonLabel: View {
    let button: ActivityBlock.Button
    let tint: Color
    let busy: Bool
    @Environment(\.colorScheme) private var scheme
    @Environment(\.activityDensity) private var density

    var body: some View {
        let prominent = button.style == "prominent"
        let foreground = prominent ? ActivityPalette.foreground(on: tint, scheme: scheme) : tint
        HStack(spacing: 5) {
            if busy {
                ProgressView().controlSize(.mini).tint(foreground)
            } else if let symbol = ActivityPalette.drawable(button.symbol) {
                Image(systemName: symbol)
            }
            Text(button.label).lineLimit(1)
        }
        .font((density == 2 ? Font.caption2 : .caption).weight(.semibold))
        .frame(maxWidth: .infinity)
        .padding(.vertical, density == 0 ? 8 : density == 1 ? 6 : 4)
        .foregroundStyle(foreground)
        .background(prominent ? tint : tint.opacity(0.15), in: Capsule())
    }
}
