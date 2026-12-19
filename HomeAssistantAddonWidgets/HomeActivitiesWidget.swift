import ActivityKit
import SwiftUI
import WidgetKit

@main
struct HomeActivitiesWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: HomeActivity.self) { context in
            card(context)
                .padding(14)
                .activityBackgroundTint(ActivityPalette.panel)
                .widgetURL(destination(context))
        } dynamicIsland: { context in
            let payload = context.state.payload
            return DynamicIsland {
                DynamicIslandExpandedRegion(.bottom) {
                    card(context, expanded: true)
                }
            } compactLeading: {
                ActivityMark(payload: payload, stale: context.isStale)
            } compactTrailing: {
                ActivityGlance(payload: payload, stale: context.isStale)
            } minimal: {
                ActivityMark(payload: payload, stale: context.isStale)
            }
            .widgetURL(destination(context))
        }
    }

    private func card(_ context: ActivityViewContext<HomeActivity>, expanded: Bool = false) -> some View {
        ActivityCard(payload: context.state.payload, stale: context.isStale,
                     liveDemoID: context.attributes.isDemo ? context.attributes.lifecycleID : nil, expanded: expanded,
                     remoteWasteID: context.attributes.isDemo ? nil : context.attributes.lifecycleID,
                     wasteFeedback: context.state.wasteFeedback)
    }

    private func destination(_ context: ActivityViewContext<HomeActivity>) -> URL? {
        if context.attributes.isDemo { return context.attributes.kind.demoURL }
        if case .waste(let pickup) = context.state.payload { return pickup.scheduleURL }
        return context.attributes.kind.remoteURL
    }
}
