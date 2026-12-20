import ActivityKit
import SwiftUI
import WidgetKit

@main
struct HomeActivitiesWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: HomeActivity.self) { context in
            LockScreenCard { card(context) }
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
