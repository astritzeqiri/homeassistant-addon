import Foundation
import Testing
@testable import HomeAssistantAddon

struct HANavigationTests {
    private let origin = try! HAOrigin("https://home.example.org:8123")

    @Test func configuredPathOpensCompanionAndKeepsWebFallback() throws {
        let destination = try #require(HANavigation(link: "/dashboard-waste/collection?view=next%20week#bins", origins: [origin]))
        #expect(destination.url.absoluteString == "homeassistant://navigate/dashboard-waste/collection?view=next%20week#bins")
        #expect(destination.fallbackURL?.absoluteString == "https://home.example.org:8123/dashboard-waste/collection?view=next%20week#bins")
    }

    @Test func absoluteLinksToEitherVerifiedEndpointOpenCompanion() throws {
        let remote = try HAOrigin("https://remote.example.org")
        for link in ["https://home.example.org:8123/config/devices/device/fixture", "https://remote.example.org/config/devices/device/fixture"] {
            let destination = try #require(HANavigation(link: link, origins: [origin, remote]))
            #expect(destination.url.absoluteString == "homeassistant://navigate/config/devices/device/fixture")
            #expect(destination.fallbackURL?.absoluteString == link)
        }
    }

    @Test func externalAndExplicitCompanionLinksKeepTheirDestination() throws {
        for link in ["https://other.example.org/page", "https://home.example.org:8443/page", "homeassistant://navigate/lovelace/waste?server=My%20Home"] {
            let destination = try #require(HANavigation(link: link, origins: [origin]))
            #expect(destination.url.absoluteString == link)
            #expect(destination.fallbackURL == nil)
        }
    }

    @Test func missingOrUnsupportedLinksStillDoNotNavigate() {
        for link: String? in [nil, "", "//other.example.org/page", "/dashboard-waste", "javascript:alert(1)", "http://home.example.org/page", String(repeating: "a", count: 201)] {
            #expect(HANavigation(link: link, origins: []) == nil)
        }
        #expect(HANavigation(link: nil, origins: [origin]) == nil)
    }
}
