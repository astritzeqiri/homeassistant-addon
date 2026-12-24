import SwiftUI
import Testing
import UIKit
@testable import HomeAssistantAddon

/// The Apple Watch and CarPlay card.
@MainActor
struct SmallActivityTests {
    private struct Case: Decodable {
        struct Expected: Decodable {
            var symbol: String?
            let title: String
            var status: String?
            var detail: String?
            var progress: Double?
            let timer: Bool
        }

        let name: String
        let blocks: [ActivityBlock]
        let expected: Expected
    }

    /// The dashboard preview runs the same cases in Tests/dashboard/preview.test.cjs.
    private static func cases() throws -> [Case] {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Fixtures/small-card.json")
        return try JSONDecoder().decode([Case].self, from: Data(contentsOf: file))
    }

    private func height(_ view: ActivityView, stale: Bool = false, size: DynamicTypeSize = .large) -> CGFloat {
        let insets = SmallActivityCard.insets
        let host = UIHostingController(rootView: SmallActivityCard(view: view, stale: stale)
            .environment(\.dynamicTypeSize, size))
        return host.sizeThatFits(in: CGSize(width: SmallActivityCard.size.width - insets.leading - insets.trailing,
                                            height: .greatestFiniteMagnitude)).height + insets.top + insets.bottom
    }

    @Test func picksTheSameContentAsTheDashboardPreview() throws {
        let cases = try Self.cases()
        #expect(cases.count >= 5)
        for item in cases {
            let small = ActivityView(template: "test", blocks: item.blocks).small
            #expect(small.symbol == item.expected.symbol, "\(item.name)")
            #expect(small.title == item.expected.title, "\(item.name)")
            #expect(small.status == item.expected.status, "\(item.name)")
            #expect(small.detail == item.expected.detail, "\(item.name)")
            #expect(small.progress?.value == item.expected.progress, "\(item.name)")
            #expect((small.timer != nil) == item.expected.timer, "\(item.name)")
        }
    }

    @Test func fitsTheSmallestWatch() throws {
        #expect(SmallActivityCard.size == CGSize(width: 152, height: 70))
        for item in try Self.cases() {
            var blocks = item.blocks
            if case .header(var header) = blocks[0] {
                header.title = String(repeating: "Long title ", count: 5)
                header.status = "A status of 24 letters.."
                blocks[0] = .header(header)
            }
            let view = ActivityView(template: "test", blocks: blocks)
            for stale in [false, true] {
                for size in [DynamicTypeSize.large, .accessibility5] {
                    let height = height(view, stale: stale, size: size)
                    #expect(height > 0 && height <= SmallActivityCard.size.height, "\(item.name): \(height) pt")
                }
            }
        }
    }
}
