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
        case (.waste, "out") where !step.done: step.done = true
        case (.printer, "pause"): step.paused = true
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
            ActivityView(template: "washer", accent: "teal", url: "/lovelace/laundry", blocks: [
                .header(.init(symbol: "washer.fill", title: "Washing machine", subtitle: "Cotton 40°", status: "Washing")),
                .progress(.init(value: 0.64, label: "Progress")),
                .columns(.init(items: [
                    .timer(.init(end: now.addingTimeInterval(1380), label: "Done in")),
                    .rows(.init(items: [.init(symbol: "tornado", label: "Spin", value: "1200 rpm")]))
                ])),
                .buttons(.init(items: [.init(id: "stop", label: "Stop", symbol: "stop.fill", style: "destructive")]))
            ])
        case .waste:
            ActivityView(template: "waste", accent: "green", url: nil, blocks: [
                .header(.init(symbol: "trash.fill", title: "Bins out tonight", subtitle: "Collected tomorrow morning",
                              status: step.done ? "Out" : nil)),
                .tiles(.init(items: [
                    .init(symbol: "leaf.fill", title: "Bio waste", subtitle: "Brown bin", color: "brown", image: "/local/waste/bio.png"),
                    .init(symbol: "trash.fill", title: "Other waste", subtitle: "Black bin", color: "black", image: "/local/waste/other-waste.png"),
                    .init(symbol: "shippingbox.fill", title: "Packaging", subtitle: "Yellow lid", color: "yellow", image: "/local/waste/packaging.png"),
                    .init(symbol: "newspaper.fill", title: "Paper", subtitle: "Green bin", color: "green", image: "/local/waste/paper.png")
                ])),
                step.done
                    ? .text(.init(text: "Thanks, the bins are out.", style: "caption"))
                    : .buttons(.init(items: [.init(id: "out", label: "Bins are out", symbol: "checkmark", style: "prominent")]))
            ], compact: .init(trailing: .init(text: "4 bins")))
        case .printer:
            ActivityView(template: "printer", accent: "orange", url: nil, blocks: [
                .header(.init(symbol: "printer.fill", title: "3D printer", subtitle: "Cable organizer",
                              status: step.paused ? "Paused" : "Printing")),
                .progress(.init(value: 0.42, text: "Layer 84 of 200", style: "ring")),
                .rows(.init(items: [
                    .init(symbol: "thermometer.medium", label: "Nozzle", value: "215 °C"),
                    .init(symbol: "square.stack.3d.up", label: "Bed", value: "60 °C")
                ])),
                .buttons(.init(items: [step.paused
                    ? .init(id: "resume", label: "Resume", symbol: "play.fill", style: "prominent")
                    : .init(id: "pause", label: "Pause", symbol: "pause.fill")]))
            ], compact: .init(trailing: .init(progress: 0.42)))
        case .watering:
            ActivityView(template: "watering", accent: "blue", url: nil, blocks: [
                .header(.init(symbol: "drop.fill", title: "Watering", subtitle: "Back garden", status: "Running")),
                .timer(.init(end: now.addingTimeInterval(step.extended ? 1020 : 720), label: "Stops in")),
                .buttons(.init(items: [
                    .init(id: "stop", label: "Stop", symbol: "stop.fill", style: "destructive"),
                    .init(id: "extend", label: step.extended ? "Added" : "+5 min", symbol: "plus")
                ]))
            ])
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
