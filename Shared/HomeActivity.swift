import ActivityKit
import Foundation

/// A Live Activity designed in Home Assistant.
///
/// The app knows nothing about what an activity is for. Home Assistant sends a
/// view made of layout blocks (`ActivityView`), and the widget draws it. A new
/// kind of activity needs no app release; only a new kind of block does, with a
/// higher `ActivityView.layoutVersion`.
struct HomeActivity: ActivityAttributes {
    let lifecycleID: UUID
    /// The activity definition's ID in Home Assistant, such as `washer`.
    let template: String
    /// The Home Assistant installation that started the activity, so a button press reaches it.
    var installationID: String?
    let isDemo: Bool

    struct ContentState: Codable, Hashable, Sendable {
        let schemaVersion: Int
        var view: ActivityView
        /// The button whose press is on its way to Home Assistant. Set only on this iPhone.
        var pressed: String?
        /// Why the last press did not go through. Set only on this iPhone.
        var feedback: String?

        init(_ view: ActivityView) {
            schemaVersion = 2
            self.view = view
        }
    }
}

/// The published contract is `schemas/activity-view.v2.schema.json` (`wire_view`).
/// Unknown fields are ignored and unknown blocks are skipped, so a newer
/// integration cannot break an older app.
struct ActivityView: Codable, Hashable, Sendable {
    /// Layout 3 adds optional cached images. Layout 2 still renders the symbol fallback.
    static let layoutVersion = 3

    let template: String
    var accent: String?
    /// Opened when the activity is tapped: a Home Assistant path, https:// or homeassistant:// link.
    var url: String?
    var blocks: [ActivityBlock]
    var compact: Compact?

    struct Compact: Codable, Hashable, Sendable {
        var leading: Glance?
        var trailing: Glance?
        var minimal: Glance?
    }

    /// One small thing for the Dynamic Island: a symbol, short text, progress or a timer.
    struct Glance: Codable, Hashable, Sendable {
        var symbol: String?
        var text: String?
        /// A fraction from 0 to 1.
        var progress: Double?
        var timer: ActivityTimer?
        var color: String?
    }

    var buttonIDs: [String] {
        blocks.flatMap { block -> [String] in
            if case .buttons(let items) = block { return items.items.map(\.id) }
            return []
        }
    }
}

struct ActivityTimer: Codable, Hashable, Sendable {
    let end: Date
    var start: Date?
    /// Counts up from `start` (or `end`) instead of down to `end`.
    var up: Bool?

    var countsUp: Bool { up ?? false }
}

enum ActivityBlock: Codable, Hashable, Sendable {
    case header(Header)
    case text(TextBlock)
    case progress(ProgressBlock)
    case timer(TimerBlock)
    case rows(Items<Row>)
    case tiles(Items<Tile>)
    case buttons(Items<Button>)
    case columns(Items<ActivityBlock>)
    case divider
    /// A block from a newer integration. It is not drawn.
    case unknown(String)

    struct Header: Codable, Hashable, Sendable {
        var symbol: String?
        var title: String?
        var subtitle: String?
        var status: String?
        var color: String?
    }

    struct TextBlock: Codable, Hashable, Sendable {
        let text: String
        var style: String?
        var color: String?
        var align: String?
    }

    struct ProgressBlock: Codable, Hashable, Sendable {
        /// A fraction from 0 to 1.
        let value: Double
        var label: String?
        var text: String?
        var color: String?
        var style: String?

        var fraction: Double { min(max(value, 0), 1) }
    }

    struct TimerBlock: Codable, Hashable, Sendable {
        let end: Date
        var start: Date?
        var up: Bool?
        var label: String?
        var color: String?

        var timer: ActivityTimer { ActivityTimer(end: end, start: start, up: up) }
    }

    struct Items<Item: Codable & Hashable & Sendable>: Codable, Hashable, Sendable {
        let items: [Item]
    }

    struct Row: Codable, Hashable, Sendable {
        var symbol: String?
        let label: String
        let value: String
        var color: String?
    }

    struct Tile: Codable, Hashable, Sendable {
        var symbol: String?
        let title: String
        var subtitle: String?
        var color: String?
        /// HA /local/ path or same-installation HTTPS URL. The app caches it ahead of display.
        var image: String?
    }

    struct Button: Codable, Hashable, Sendable {
        let id: String
        let label: String
        var symbol: String?
        var color: String?
        var style: String?
    }

    private enum Key: String, CodingKey { case type }

    init(from decoder: Decoder) throws {
        let type = try decoder.container(keyedBy: Key.self).decode(String.self, forKey: .type)
        switch type {
        case "header": self = .header(try Header(from: decoder))
        case "text": self = .text(try TextBlock(from: decoder))
        case "progress": self = .progress(try ProgressBlock(from: decoder))
        case "timer": self = .timer(try TimerBlock(from: decoder))
        case "rows": self = .rows(try Items(from: decoder))
        case "tiles": self = .tiles(try Items(from: decoder))
        case "buttons": self = .buttons(try Items(from: decoder))
        case "columns": self = .columns(try Items(from: decoder))
        case "divider": self = .divider
        default: self = .unknown(type)
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: Key.self)
        try container.encode(type, forKey: .type)
        switch self {
        case .header(let value): try value.encode(to: encoder)
        case .text(let value): try value.encode(to: encoder)
        case .progress(let value): try value.encode(to: encoder)
        case .timer(let value): try value.encode(to: encoder)
        case .rows(let value): try value.encode(to: encoder)
        case .tiles(let value): try value.encode(to: encoder)
        case .buttons(let value): try value.encode(to: encoder)
        case .columns(let value): try value.encode(to: encoder)
        case .divider, .unknown: break
        }
    }

    var type: String {
        switch self {
        case .header: "header"
        case .text: "text"
        case .progress: "progress"
        case .timer: "timer"
        case .rows: "rows"
        case .tiles: "tiles"
        case .buttons: "buttons"
        case .columns: "columns"
        case .divider: "divider"
        case .unknown(let type): type
        }
    }
}
