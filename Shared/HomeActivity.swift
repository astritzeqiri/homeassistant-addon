import ActivityKit
import Foundation

enum ActivityKind: String, Codable, CaseIterable, Identifiable, Sendable {
    case waste, printer, irrigation
    /// Defined in Home Assistant and drawn from the blocks in `CustomActivity`.
    case custom

    var id: Self { self }
    /// Kinds with a designed demo in the app. Custom activities come from Home Assistant.
    static let designed: [ActivityKind] = [.waste, .printer, .irrigation]

    var shortName: String {
        switch self {
        case .waste: "Waste"
        case .printer: "3D printer"
        case .irrigation: "Irrigation"
        case .custom: "Custom"
        }
    }

    var title: String {
        switch self {
        case .waste: "Waste collection"
        case .printer: "3D printer"
        case .irrigation: "Irrigation"
        case .custom: "Home Assistant"
        }
    }

    var symbol: String {
        switch self {
        case .waste: "trash"
        case .printer: "cube.transparent"
        case .irrigation: "sprinkler.fill"
        case .custom: "house.fill"
        }
    }
}

struct HomeActivity: ActivityAttributes {
    let lifecycleID: UUID
    let kind: ActivityKind
    let isDemo: Bool

    struct ContentState: Codable, Hashable, Sendable {
        let schemaVersion: Int
        var payload: ActivityPayload
        var wasteFeedback: WasteAcknowledgementFeedback?

        init(_ payload: ActivityPayload) {
            schemaVersion = 1
            self.payload = payload
        }
    }
}

enum ActivityPayload: Codable, Hashable, Sendable {
    case waste(WastePickup)
    case printer(PrintJob)
    case irrigation(WateringSession)
    case custom(CustomActivity)

    var kind: ActivityKind {
        switch self {
        case .waste: .waste
        case .printer: .printer
        case .irrigation: .irrigation
        case .custom: .custom
        }
    }

    // Wire form: exactly one key naming the kind, such as {"waste": {...}}.
    // Remote content arrives through APNs, so this shape is part of the
    // published contract in schemas/apns-liveactivity.v1.schema.json.
    private enum CodingKeys: String, CodingKey { case waste, printer, irrigation, custom }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        guard container.allKeys.count == 1, let key = container.allKeys.first else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Expected one activity payload"))
        }
        switch key {
        case .waste: self = .waste(try container.decode(WastePickup.self, forKey: .waste))
        case .printer: self = .printer(try container.decode(PrintJob.self, forKey: .printer))
        case .irrigation: self = .irrigation(try container.decode(WateringSession.self, forKey: .irrigation))
        case .custom: self = .custom(try container.decode(CustomActivity.self, forKey: .custom))
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .waste(let value): try container.encode(value, forKey: .waste)
        case .printer(let value): try container.encode(value, forKey: .printer)
        case .irrigation(let value): try container.encode(value, forKey: .irrigation)
        case .custom(let value): try container.encode(value, forKey: .custom)
        }
    }
}

enum WasteKind: String, Codable, Hashable, Sendable {
    case bio, residual, paper, packaging, glass, hazardous

    var english: String {
        switch self {
        case .bio: "Bio waste"
        case .residual: "Other waste"
        case .paper: "Paper"
        case .packaging: "Mixed packaging"
        case .glass: "Glass"
        case .hazardous: "Hazardous waste"
        }
    }

    var slovenian: String {
        switch self {
        case .bio: "Biološki odpadki"
        case .residual: "Ostali odpadki"
        case .paper: "Papir"
        case .packaging: "Mešana embalaža"
        case .glass: "Steklo"
        case .hazardous: "Nevarni odpadki"
        }
    }
}

enum PackagingContainer: String, Codable, CaseIterable, Identifiable, Sendable {
    case bin, bag

    var id: Self { self }
    var title: String { self == .bin ? "Yellow-lid bin" : "Collection bag" }
}

struct WastePickup: Codable, Hashable, Sendable {
    let items: [WasteKind]
    let readyBy: Date
    let packaging: PackagingContainer
    var prepared: Bool
    var acknowledgementInstallationID: String?

    var scheduleURL: URL? {
        guard let id = acknowledgementInstallationID else { return ActivityKind.waste.remoteURL }
        return URL(string: "home-live://waste/\(id)")
    }

    func container(for kind: WasteKind) -> String {
        switch kind {
        case .bio: "Brown bin"
        case .residual: "Black bin"
        case .paper: "Green bin"
        case .packaging: packaging.title
        case .glass, .hazardous: "Collection point"
        }
    }

    func assetName(for kind: WasteKind) -> String? {
        switch kind {
        case .bio: "BinBio"
        case .residual: "BinResidual"
        case .paper: "BinPaper"
        case .packaging: packaging == .bin ? "BinPackaging" : "BagPackaging"
        case .glass, .hazardous: nil
        }
    }
}

enum WasteAcknowledgementFeedback: String, Codable, Hashable, Sendable {
    case checking, offline, uncertain, timedOut, changed, sourceUnavailable, closed, signIn

    var message: LocalizedStringResource {
        switch self {
        case .checking: "Checking with Home Assistant…"
        case .offline: "Home Assistant is unreachable. Try again when connected."
        case .uncertain: "Couldn’t confirm. Tap to check again."
        case .timedOut: "Home Assistant took too long. Try again."
        case .changed: "The collection changed. Open the schedule."
        case .sourceUnavailable: "Home Assistant couldn’t check the schedule. Try again."
        case .closed: "This reminder can no longer be marked."
        case .signIn: "Open the app and check your Home Assistant connection."
        }
    }
}

struct ActivityCountdown: Codable, Hashable, Sendable {
    let start: Date
    let end: Date

    var interval: ClosedRange<Date> { start...max(start, end) }
}

struct PrintJob: Codable, Hashable, Sendable {
    enum Stage: String, Codable, Hashable, Sendable {
        case preparing, printing, paused, failed, complete
        var title: String { rawValue.capitalized }
    }

    var stage: Stage
    var progress: Int
    var countdown: ActivityCountdown?
    var pausedSeconds: Int?
    let visibleJobName: String?
}

struct WateringSession: Codable, Hashable, Sendable {
    enum Stage: String, Codable, Hashable, Sendable {
        case watering, paused, inactive, error
        var title: String { rawValue.capitalized }
    }

    var stage: Stage
    let zone: String
    var countdown: ActivityCountdown?
    var pausedSeconds: Int?
    var extended: Bool
}

/// A Live Activity that Home Assistant defines, drawn from a fixed set of blocks.
///
/// Home Assistant fills these fields from templates (`core/custom.py`), so a new
/// activity needs no app release. Unknown styles and accents fall back to
/// defaults, and unknown fields are ignored, so a newer integration cannot break
/// an older app. The app reports `layoutVersion` when it registers; a new block
/// needs an app release and a higher version.
struct CustomActivity: Codable, Hashable, Sendable {
    static let layoutVersion = 1

    enum Style: String, Sendable { case standard, progress, timer, list }

    enum Accent: String, Sendable { case blue, teal, green, yellow, orange, red, pink, purple, indigo, gray }

    struct Timer: Codable, Hashable, Sendable {
        /// Counts down to `end`. Counting up, it counts from `start`, or from `end` without one.
        let end: Date
        let start: Date?
        let countsDown: Bool?

        var down: Bool { countsDown ?? true }
        var origin: Date { down ? end : (start ?? end) }
    }

    struct Row: Codable, Hashable, Sendable {
        let label: String
        let value: String
        let symbol: String?
    }

    let template: String
    let style: String?
    let title: String
    let subtitle: String?
    let symbol: String?
    let accent: String?
    let status: String?
    /// A fraction from 0 to 1.
    let progress: Double?
    let timer: Timer?
    let rows: [Row]?
    let compact: String?

    var layout: Style { style.flatMap(Style.init(rawValue:)) ?? .standard }
    var tint: Accent { accent.flatMap(Accent.init(rawValue:)) ?? .blue }
    var visibleRows: [Row] { Array((rows ?? []).prefix(4)) }
    var fraction: Double? { progress.map { min(max($0, 0), 1) } }
}
