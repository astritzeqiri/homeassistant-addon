import ActivityKit
import Foundation

enum DemoScenario: String, CaseIterable, Identifiable {
    case upcoming, combined, multiple, acknowledged, preparing, printing, watering, paused, failed, complete, inactive, stale
    case laundry, charging, overview

    var id: Self { self }
    var title: String { rawValue.capitalized }

    static func choices(for kind: ActivityKind) -> [Self] {
        switch kind {
        case .waste: [.upcoming, .combined, .multiple, .acknowledged, .stale]
        case .printer: [.printing, .preparing, .paused, .failed, .complete, .stale]
        case .irrigation: [.watering, .paused, .inactive, .failed, .stale]
        case .custom: [.laundry, .charging, .overview, .stale]
        }
    }

    func content(for kind: ActivityKind, packaging: PackagingContainer, showJobName: Bool, now: Date) -> ActivityContent<HomeActivity.ContentState> {
        let payload: ActivityPayload

        switch kind {
        case .waste:
            let items: [WasteKind] = switch self {
            case .combined: [.bio, .packaging]
            case .multiple: [.bio, .residual, .paper, .packaging]
            default: [.bio]
            }
            let calendar = Calendar.current
            let tomorrow = calendar.date(byAdding: .day, value: 1, to: now) ?? now
            let readyBy = calendar.date(bySettingHour: 6, minute: 0, second: 0, of: tomorrow) ?? tomorrow
            payload = .waste(WastePickup(items: items, readyBy: readyBy, packaging: packaging, prepared: self == .acknowledged))
        case .printer:
            let stage: PrintJob.Stage = switch self {
            case .preparing: .preparing
            case .paused: .paused
            case .failed: .failed
            case .complete: .complete
            default: .printing
            }
            let progress = stage == .preparing ? 0 : stage == .complete ? 100 : 64
            let countdown = ActivityCountdown(start: now.addingTimeInterval(-2400), end: now.addingTimeInterval(1380))
            payload = .printer(PrintJob(stage: stage, progress: progress, countdown: stage == .printing ? countdown : nil, pausedSeconds: stage == .paused ? 1380 : nil, visibleJobName: showJobName ? "Cable organizer" : nil))
        case .irrigation:
            let stage: WateringSession.Stage = switch self {
            case .paused: .paused
            case .inactive: .inactive
            case .failed: .error
            default: .watering
            }
            let countdown = ActivityCountdown(start: now.addingTimeInterval(-480), end: now.addingTimeInterval(720))
            payload = .irrigation(WateringSession(stage: stage, zone: "Back garden", countdown: stage == .watering ? countdown : nil, pausedSeconds: stage == .paused ? 720 : nil, extended: false))
        case .custom:
            payload = .custom(Self.custom(self, now: now))
        }

        let staleDate = now.addingTimeInterval(self == .stale ? -60 : 1800)
        return ActivityContent(state: HomeActivity.ContentState(payload), staleDate: staleDate)
    }
}

extension DemoScenario {
    /// Examples of activities Home Assistant can define, one per style.
    static func custom(_ scenario: DemoScenario, now: Date) -> CustomActivity {
        switch scenario {
        case .charging:
            CustomActivity(template: "car", style: "timer", title: "Car charging", subtitle: "Garage charger",
                           symbol: "bolt.car.fill", accent: "green", status: "Charging", progress: nil,
                           timer: .init(end: now.addingTimeInterval(3600), start: now.addingTimeInterval(-1800), countsDown: true),
                           rows: [.init(label: "Battery", value: "68%", symbol: "battery.75percent")], compact: nil)
        case .overview:
            CustomActivity(template: "away", style: "list", title: "Away mode", subtitle: nil,
                           symbol: "house.fill", accent: "indigo", status: "1 open", progress: nil, timer: nil,
                           rows: [.init(label: "Front door", value: "Locked", symbol: "lock.fill"),
                                  .init(label: "Garage", value: "Closed", symbol: "door.garage.closed"),
                                  .init(label: "Windows", value: "1 open", symbol: "window.vertical.open"),
                                  .init(label: "Alarm", value: "Armed", symbol: "shield.lefthalf.filled")],
                           compact: "1 open")
        default:
            CustomActivity(template: "washer", style: "progress", title: "Washing machine", subtitle: "Cotton 40°",
                           symbol: "washer.fill", accent: "teal", status: "Washing", progress: 0.64,
                           timer: .init(end: now.addingTimeInterval(1380), start: nil, countsDown: true),
                           rows: [.init(label: "Spin", value: "1200 rpm", symbol: nil)], compact: nil)
        }
    }
}
