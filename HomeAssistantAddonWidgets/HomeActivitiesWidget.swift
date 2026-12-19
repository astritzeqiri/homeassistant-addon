import ActivityKit
import SwiftUI
import WidgetKit

@main
struct HomeActivitiesWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: HomeActivity.self) { context in
            ActivityCard(payload: context.state.payload, stale: context.isStale, liveDemoID: demoID(context))
                .padding(14)
                .activityBackgroundTint(ActivityPalette.panel)
                .widgetURL(context.attributes.isDemo ? context.attributes.kind.demoURL : context.attributes.kind.remoteURL)
        } dynamicIsland: { context in
            let payload = context.state.payload
            return DynamicIsland {
                DynamicIslandExpandedRegion(.bottom) {
                    ActivityCard(payload: payload, stale: context.isStale, liveDemoID: demoID(context), expanded: true)
                }
            } compactLeading: {
                ActivityMark(payload: payload, stale: context.isStale)
            } compactTrailing: {
                ActivityGlance(payload: payload, stale: context.isStale)
            } minimal: {
                ActivityMark(payload: payload, stale: context.isStale)
            }
            .widgetURL(context.attributes.isDemo ? context.attributes.kind.demoURL : context.attributes.kind.remoteURL)
        }
    }

    private func demoID(_ context: ActivityViewContext<HomeActivity>) -> UUID? {
        context.attributes.isDemo ? context.attributes.lifecycleID : nil
    }
}
