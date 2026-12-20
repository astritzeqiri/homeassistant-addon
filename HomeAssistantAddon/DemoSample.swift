import ActivityKit
import Foundation

/// Offline examples of what Home Assistant can design. They use the same blocks
/// a real activity does; the app has no special knowledge of any of them.
enum DemoSample: String, CaseIterable, Identifiable {
    case washer, waste, printer, watering, away

    var id: Self { self }

    var title: String {
        switch self {
        case .washer: "Washer"
        case .waste: "Bins"
        case .printer: "Printer"
        case .watering: "Garden"
        case .away: "Away"
        }
    }

    /// Each press moves the sample to another step, the way an action in Home Assistant would.
    struct Step: Hashable {
        var done = false
        var paused = false
        var extended = false
    }

    func next(_ step: Step, pressed button: String) -> Step? {
        var step = step
        switch (self, button) {
        case (.waste, "done") where !step.done: step.done = true
        case (.printer, "pause"), (.washer, "pause"): step.paused = true
        case (.printer, "resume"): step.paused = false
        case (.watering, "extend") where !step.extended: step.extended = true
        case (.watering, "stop"), (.washer, "stop"): return nil
        default: return step
        }
        return step
    }

    func view(_ step: Step = Step(), now: Date = .now, stale: Bool = false) -> ActivityView {
        switch self {
        case .washer:
            // The washing machine example in docs/custom-activities.md.
            ActivityView(template: "washer", accent: "teal", url: "/lovelace/laundry", blocks: [
                .header(.init(symbol: "washer.fill", title: "Washing machine", subtitle: "Cotton 40°",
                              status: step.paused ? "Paused" : "Washing")),
                .progress(.init(value: 0.64)),
                .columns(.init(items: [
                    .timer(.init(end: now.addingTimeInterval(1380), label: "Done in")),
                    .rows(.init(items: [.init(symbol: "tornado", label: "Spin", value: "1200 rpm")]))
                ])),
                .buttons(.init(items: (step.paused ? [] : [.init(id: "pause", label: "Pause", symbol: "pause.fill")])
                    + [.init(id: "stop", label: "Stop", symbol: "stop.fill", style: "destructive")]))
            ], compact: .init(trailing: .init(progress: 0.64)))
        case .waste:
            // What the integration's Waste collection preset renders the evening before four bins.
            ActivityView(template: "waste", accent: "orange", url: "/calendar", blocks: [
                .header(.init(symbol: "trash", title: "Waste collection",
                              status: step.done ? "Prepared" : "Tomorrow", color: step.done ? "green" : "orange")),
                .tiles(.init(items: [
                    .init(symbol: "leaf.fill", title: "Bio waste", subtitle: "Brown bin", color: "brown", image: "/local/waste/bio.png"),
                    .init(symbol: "shippingbox.fill", title: "Mixed packaging", subtitle: "Yellow-lid bin", color: "yellow",
                          image: "/local/waste/packaging.png"),
                    .init(symbol: "trash.fill", title: "Other waste", subtitle: "Black bin", color: "black", image: "/local/waste/other-waste.png"),
                    .init(symbol: "newspaper.fill", title: "Paper", subtitle: "Green bin", color: "green", image: "/local/waste/paper.png")
                ])),
                .text(.init(text: step.done ? "Bins are out" : "Put out tonight · Ready by 06:00", style: "caption", color: "secondary"))
            ] + (step.done ? [] : [
                .buttons(.init(items: [.init(id: "done", label: "Bins are out", symbol: "checkmark", style: "prominent")]))
            ]), compact: .init(leading: .init(symbol: "trash.fill"), trailing: .init(text: step.done ? "Ready" : "4 out")))
        case .printer:
            // What the integration's 3D print preset renders with progress, finish time, pause and resume.
            ActivityView(template: "printer", accent: "purple", url: nil, blocks: [
                .header(.init(symbol: "cube.transparent", title: "3D print",
                              status: step.paused ? "Paused" : "Printing", color: step.paused ? "orange" : "purple")),
                .progress(.init(value: 0.42, text: "42%", color: "purple"))
            ] + (step.paused ? [] : [.timer(.init(end: now.addingTimeInterval(4920), label: "Estimated finish"))]) + [
                .buttons(.init(items: [step.paused
                    ? .init(id: "resume", label: "Resume", symbol: "play.fill")
                    : .init(id: "pause", label: "Pause", symbol: "pause.fill")]))
            ], compact: .init(leading: .init(symbol: "cube.transparent", color: "purple"), trailing: .init(progress: 0.42)))
        case .watering:
            // What the integration's Watering preset renders with a finish time and stop and extend scripts.
            ActivityView(template: "watering", accent: "teal", url: nil, blocks: [
                .header(.init(symbol: "sprinkler.and.droplets.fill", title: "Watering", subtitle: "Back garden",
                              status: step.extended ? "Extended" : "On")),
                .timer(.init(end: now.addingTimeInterval(step.extended ? 1020 : 720), label: "Time left", color: "teal")),
                .buttons(.init(items: [.init(id: "stop", label: "Stop", symbol: "stop.fill", style: "destructive")]
                    + (step.extended ? [] : [.init(id: "extend", label: "+5 min", symbol: "plus")])))
            ], compact: .init(leading: .init(symbol: "drop.fill", color: "teal"), trailing: .init(timer: .init(end: now.addingTimeInterval(step.extended ? 1020 : 720)))))
        case .away:
            ActivityView(template: "away", accent: "indigo", url: nil, blocks: [
                .header(.init(symbol: "house.fill", title: "Away mode", status: "1 open", color: "orange")),
                .rows(.init(items: [
                    .init(symbol: "lock.fill", label: "Front door", value: "Locked"),
                    .init(symbol: "door.garage.closed", label: "Garage", value: "Closed"),
                    .init(symbol: "window.vertical.open", label: "Kitchen window", value: "Open", color: "orange"),
                    .init(symbol: "shield.lefthalf.filled", label: "Alarm", value: "Armed")
                ]))
            ], compact: .init(trailing: .init(text: "1 open", color: "orange")))
        }
    }

    func content(_ step: Step = Step(), now: Date = .now) -> ActivityContent<HomeActivity.ContentState> {
        ActivityContent(state: HomeActivity.ContentState(view(step, now: now)), staleDate: now.addingTimeInterval(1800))
    }
}
