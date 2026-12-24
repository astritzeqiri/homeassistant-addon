import ActivityKit
import SwiftUI
import WidgetKit

@main
struct HomeActivitiesWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: HomeActivity.self) { context in
            LiveActivityCard(view: context.state.view, stale: context.isStale) { card(context) }
                .widgetURL(destination(context))
        } dynamicIsland: { context in
            let view = context.state.view
            let accent = ActivityPalette.accent(view, scheme: .dark)
            return DynamicIsland {
                DynamicIslandExpandedRegion(.bottom) {
                    card(context, expanded: true)
                }
            } compactLeading: {
                GlanceView(glance: view.leading, accent: accent, stale: false)
            } compactTrailing: {
                GlanceView(glance: view.trailing, accent: accent, stale: context.isStale)
            } minimal: {
                GlanceView(glance: view.minimal, accent: accent, stale: context.isStale)
            }
            .widgetURL(destination(context))
        }
        .drawnForWatchAndCarPlay()
    }

    private func card(_ context: ActivityViewContext<HomeActivity>, expanded: Bool = false) -> some View {
        ActivityCard(view: context.state.view, stale: context.isStale, lifecycleID: context.attributes.lifecycleID,
                     pressed: context.state.pressed, feedback: context.state.feedback, expanded: expanded,
                     installationID: context.attributes.installationID)
    }

    /// The app opens the activity's own link against the Home Assistant that sent it.
    private func destination(_ context: ActivityViewContext<HomeActivity>) -> URL? {
        if context.attributes.isDemo {
            return URL(string: "home-live-demo://activity/\(context.attributes.template)")
        }
        var parts = URLComponents()
        parts.scheme = "home-live"
        parts.host = "open"
        parts.queryItems = [
            context.attributes.installationID.map { URLQueryItem(name: "installation", value: $0) },
            context.state.view.url.map { URLQueryItem(name: "url", value: $0) }
        ].compactMap { $0 }
        return parts.url
    }
}

private extension WidgetConfiguration {
    /// Without this, Apple Watch and CarPlay show only the two small Dynamic Island items.
    func drawnForWatchAndCarPlay() -> some WidgetConfiguration {
        if #available(iOS 18.0, *) {
            return supplementalActivityFamilies([.small])
        } else {
            return self
        }
    }
}

/// The Lock Screen card, or the small one on Apple Watch and CarPlay.
private struct LiveActivityCard<Content: View>: View {
    let view: ActivityView
    let stale: Bool
    @ViewBuilder let content: Content

    var body: some View {
        if #available(iOS 18.0, *) {
            FamilyCard(view: view, stale: stale) { content }
        } else {
            LockScreenCard { content }
        }
    }
}

@available(iOS 18.0, *)
private struct FamilyCard<Content: View>: View {
    let view: ActivityView
    let stale: Bool
    @ViewBuilder let content: Content
    @Environment(\.activityFamily) private var family
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        if family == .small {
            SmallActivityCard(view: view, stale: stale)
                .padding(SmallActivityCard.insets)
                .activityBackgroundTint(ActivityPalette.panel(scheme))
        } else {
            LockScreenCard { content }
        }
    }
}

/// Picks the background tint from the same colour scheme the card's text uses. A dynamic UIColor tint can
/// resolve to the other scheme on the Lock Screen and leave white text on a light panel.
private struct LockScreenCard<Content: View>: View {
    @ViewBuilder let content: Content
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        content
            .padding(14)
            .activityBackgroundTint(ActivityPalette.panel(scheme))
    }
}
