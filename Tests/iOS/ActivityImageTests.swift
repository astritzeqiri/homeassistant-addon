import Foundation
import SwiftUI
import Testing
import UIKit
@testable import HomeAssistantAddon

@MainActor
struct ActivityImageTests {
    @Test func dashboardTestActivityFitsWithoutClippingItsContent() throws {
        // Same six blocks as dashboard.test_live_payload, including its final action.
        let data = Data(#"{"schemaVersion":2,"view":{"template":"live_update","blocks":[{"type":"header","title":"Test Live Activity","subtitle":"Ends on its own in two minutes","symbol":"house.fill","status":"Test"},{"type":"text","text":"Sent from the Live Activities dashboard"},{"type":"progress","value":0.5,"text":"50%"},{"type":"timer","end":1893456120},{"type":"rows","items":[{"label":"Sent by","value":"Dashboard","symbol":"iphone"}]},{"type":"buttons","items":[{"id":"HOME_LIVE_ACTIVITIES_TEST","label":"Press me"}]}]}}"#.utf8)
        var view = try JSONDecoder().decode(HomeActivity.ContentState.self, from: data).view
        view.blocks[3] = .timer(.init(end: .now.addingTimeInterval(120)))
        for width in [320.0, 358.0, 371.0, 408.0] {
            for expanded in [false, true] {
                for largeText in [false, true] {
                    let card = ActivityCard(view: view, expanded: expanded)
                    // Measure natural content, before FirstFitLayout can cap the height.
                    let heights = try [0, 1, 2].map { density in
                        let renderer = ImageRenderer(content: card.content(density: density)
                            .padding(.horizontal, expanded ? 19 : 14)
                            .padding(.top, expanded ? 21 : 14).padding(.bottom, 14)
                            .frame(width: width)
                            .environment(\.dynamicTypeSize, largeText ? .xxxLarge : .large))
                        return try #require(renderer.uiImage).size.height
                    }
                    #expect(heights.min()! <= 160,
                            "Dashboard test at \(width) pt, expanded \(expanded), large text \(largeText): \(heights)")
                }
            }
        }
        for expanded in [false, true] {
            let renderer = ImageRenderer(content: ActivityCard(view: view, expanded: expanded)
                .padding(.horizontal, expanded ? 19 : 14)
                .padding(.top, expanded ? 21 : 14).padding(.bottom, 14)
                .frame(width: 371).background(ActivityPalette.panel(.dark))
                .environment(\.colorScheme, .dark))
            renderer.scale = 3
            let image = try #require(renderer.uiImage)
            #expect(image.size.height <= 160)
            let destination = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("dashboard-test-\(expanded ? "expanded" : "lock").png")
            try #require(image.pngData()).write(to: destination)
        }
    }

    @Test func vacuumSummaryFitsWithinBudget() throws {
        let data = Data(#"{"schemaVersion":2,"view":{"template":"vacuum","blocks":[{"type":"header","title":"Roborock Saros 10R","subtitle":"Cycle in progress","symbol":"house.fill","status":"Running"},{"type":"progress","value":0.68,"label":"Cleaning progress"},{"type":"rows","items":[{"label":"Battery","value":"86%"},{"label":"Cleaned area","value":"48 m²"},{"label":"Cleaning time","value":"24 min"},{"label":"Current room","value":"Kitchen"}]},{"type":"text","text":"32 min left","style":"caption","color":"red"},{"type":"buttons","items":[{"id":"pause","label":"Pause"},{"id":"resume","label":"Resume","style":"prominent"},{"id":"return","label":"Return to dock"}]}]}}"#.utf8)
        var view = try JSONDecoder().decode(HomeActivity.ContentState.self, from: data).view
        let full = ActivityCard(view: view)
        let fullHeights = try [0, 1, 2].map { density in
            try #require(ImageRenderer(content: full.content(density: density).padding(14).frame(width: 371)).uiImage).size.height
        }
        // A shorter summary with two rows leaves room for the controls.
        if case .rows(let rows) = view.blocks[2] {
            view.blocks[2] = .rows(.init(items: Array(rows.items.prefix(2))))
        }
        for width in [320.0, 371.0, 408.0] {
            for expanded in [false, true] {
                let card = ActivityCard(view: view, expanded: expanded)
                let heights = try [0, 1, 2].map { density in
                    try #require(ImageRenderer(content: card.content(density: density)
                        .padding(.horizontal, expanded ? 19 : 14)
                        .padding(.top, expanded ? 21 : 14).padding(.bottom, 14).frame(width: width)).uiImage).size.height
                }
                #expect(heights.min()! <= 160, "Vacuum summary at \(width) pt, expanded \(expanded): \(heights)")
                if width == 371, !expanded {
                    #expect(heights.min()! < fullHeights.min()!)
                }
            }
        }
    }

    @Test func dashboardArtworkIsBundledAtPresentationSize() throws {
        #expect(ActivityImages.builtins.count == 4)
        for path in ActivityImages.builtins.keys {
            let image = try #require(ActivityImages.image(path, installation: nil))
            #expect(image.size.height <= 44 && image.size.width <= 44)
            #expect(image.cgImage?.alphaInfo != CGImageAlphaInfo.none)
        }
        #expect(ActivityImages.image("/local/missing.png", installation: nil) == nil)
        #expect(ActivityImages.image("javascript:bad", installation: nil) == nil)
    }

    @Test @MainActor func onlyImagesAnActivityUsesAreRequested() {
        #expect(ActivityImageSync.sources(in: .object(["custom": .array([])])).isEmpty)
        let status = HAJSON.object(["custom": .array([.object(["images": .array([
            .string("/local/a.png"), .string("/local/a.png"), .string("javascript:bad")])])])])
        #expect(ActivityImageSync.sources(in: status) == ["/local/a.png"])
    }

    @Test func absoluteImageURLsOnlyUseTheVerifiedOrigin() throws {
        let origin = try HAOrigin("https://ha.example")
        #expect(ActivityImageSync.requestPath("https://ha.example/local/waste/bio.png", origin: origin) == "/local/waste/bio.png")
        #expect(ActivityImageSync.requestPath("/local/waste/bio.png", origin: origin) == "/local/waste/bio.png")
        for source in ["https://elsewhere.example/local/a.png", "http://ha.example/local/a.png",
                       "https://ha.example:8443/local/a.png", "//ha.example/local/a.png",
                       "https://user:secret@ha.example/local/a.png", "/local/a.png?token=secret",
                       "/local/%2e%2e/a.png", "/local/../a.png", "/api/config", "/local/a.svg"] {
            #expect(ActivityImageSync.requestPath(source, origin: origin) == nil)
        }
    }

    @Test func imagesRoundTripAndUnknownImagesRetainTheirFallback() throws {
        let data = Data(#"{"schemaVersion":2,"view":{"template":"bins","blocks":[{"type":"tiles","items":[{"title":"Bio waste","symbol":"leaf.fill","image":"/local/waste/bio.png"},{"title":"Custom","symbol":"trash.fill","image":"/local/custom.png"}]}]}}"#.utf8)
        let state = try JSONDecoder().decode(HomeActivity.ContentState.self, from: data)
        guard case .tiles(let tiles) = state.view.blocks[0] else { Issue.record("Expected tiles"); return }
        #expect(tiles.items[0].image == "/local/waste/bio.png")
        #expect(tiles.items[1].symbol == "trash.fill")
        #expect(ActivityImages.image(tiles.items[1].image, installation: nil) == nil)
        #expect(try JSONDecoder().decode(HomeActivity.ContentState.self, from: JSONEncoder().encode(state)) == state)
    }

    @Test func downloadedImagesAreSmallAndIsolatedByInstallation() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let data = UIGraphicsImageRenderer(size: CGSize(width: 300, height: 360)).pngData { context in
            UIColor.brown.setFill(); context.fill(CGRect(x: 0, y: 0, width: 300, height: 360))
        }
        let source = "/local/household.png"
        try ActivityImages.store(data, source: source, installation: "home-a", root: root)
        let first = ActivityImages.file(source, installation: "home-a", root: root)
        let second = ActivityImages.file(source, installation: "home-b", root: root)
        #expect(first != second)
        #expect(!FileManager.default.fileExists(atPath: second.path))
        let image = try #require(UIImage(data: Data(contentsOf: first), scale: 3))
        #expect(image.size.height <= 44 && image.size.width <= 44)
        #expect(ActivityImages.thumbnail(Data("not an image".utf8)) == nil)
        #expect(ActivityImages.thumbnail(Data(repeating: 0, count: 2_000_001)) == nil)
        #expect(!first.path.contains("household"))
    }

    @Test func wasteArtworkRendersInBothAppearances() throws {
        for dark in [false, true] {
            let renderer = ImageRenderer(content: ActivityCard(view: DemoSample.waste.view())
                .padding(14).frame(width: 358)
                .background(dark ? Color(red: 0.08, green: 0.11, blue: 0.13) : Color(white: 0.96))
                .environment(\.colorScheme, dark ? .dark : .light))
            renderer.scale = 3
            let image = try #require(renderer.uiImage)
            #expect(image.size.height <= 160)
            let destination = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent(dark ? "waste-images-dark.png" : "waste-images-light.png")
            try #require(image.pngData()).write(to: destination)
        }
    }

    @Test func wasteContentFitsBeforeTheOuterFrameIsApplied() throws {
        // Check the content's natural height, so a 160pt outer frame cannot hide clipping.
        // The demo carries the preset's caption and longest bin labels.
        let view = DemoSample.waste.view()
        for width in [320.0, 358.0, 371.0, 408.0] {
            for expanded in [false, true] {
                for (stale, feedback) in [(false, nil as String?), (true, nil), (false, "Could not reach Home Assistant"),
                                          (true, "Could not reach Home Assistant")] {
                    let card = ActivityCard(view: view, stale: stale, feedback: feedback, expanded: expanded)
                    let heights = try [0, 1, 2].map { density in
                        let renderer = ImageRenderer(content: card.content(density: density)
                            .padding(.horizontal, expanded ? 19 : 14)
                            .padding(.top, expanded ? 21 : 14).padding(.bottom, 14).frame(width: width))
                        return try #require(renderer.uiImage).size.height
                    }
                    #expect(heights.min()! <= 160, "\(width) pt, expanded \(expanded), stale \(stale): \(heights)")
                }
                let large = ActivityCard(view: view, expanded: expanded)
                let largeRenderer = ImageRenderer(content: large.content(density: 2)
                    .padding(.horizontal, expanded ? 19 : 14).padding(.top, expanded ? 21 : 14).padding(.bottom, 14)
                    .frame(width: width).environment(\.dynamicTypeSize, .xxxLarge))
                let largeHeight = try #require(largeRenderer.uiImage).size.height
                #expect(largeHeight <= 160, "Large text at \(width) pt, expanded \(expanded): \(largeHeight)")
            }
        }
    }

    @Test func wasteCardsWithFewerBinsFitAndAreSaved() throws {
        // Renders one to four bins as on the Lock Screen and expanded, and saves PNGs for review.
        for count in 1...4 {
            var view = DemoSample.waste.view()
            if case .tiles(let tiles) = view.blocks[1] {
                view.blocks[1] = .tiles(.init(items: Array(tiles.items.prefix(count))))
            }
            for expanded in [false, true] {
                let card = ActivityCard(view: view, expanded: expanded)
                    .padding(.horizontal, expanded ? 19 : 14).padding(.top, expanded ? 21 : 14).padding(.bottom, 14)
                    .background(expanded ? Color.black : ActivityPalette.panel)
                    .frame(width: 371)
                    .environment(\.colorScheme, expanded ? .dark : .light)
                let renderer = ImageRenderer(content: card)
                renderer.scale = 3
                let image = try #require(renderer.uiImage)
                #expect(image.size.height <= 160, "\(count) bins, expanded \(expanded): \(image.size.height)")
                let destination = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                    .appendingPathComponent("waste-\(count)-\(expanded ? "expanded" : "lock").png")
                try #require(image.pngData()).write(to: destination)
            }
        }
    }

    @Test func wasteBinsKeepLargePicturesWhenTextMustTighten() throws {
        // Header, four bins, caption and a button: Compact does not fit, so the first fitting
        // layout must be tight text with 28 pt pictures, not the 14 pt last resort.
        let card = ActivityCard(view: DemoSample.waste.view())
        for width in [358.0, 371.0, 408.0] {
            let heights = try ActivityCard.layouts.map { layout in
                try #require(ImageRenderer(content: card.content(density: layout.density, roomyArt: layout.roomyArt)
                    .padding(14).frame(width: width)).uiImage).size.height
            }
            let chosen = try #require(heights.firstIndex { $0 <= 160.5 }, "No layout fits at \(width) pt: \(heights)")
            #expect(chosen < 3, "Waste card fell back to 14 pt pictures at \(width) pt: \(heights)")
            #expect(heights[2] > heights[3], "Roomy pictures should be taller than the last resort: \(heights)")
        }
    }
}
