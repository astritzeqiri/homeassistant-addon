# Home Assistant Live Activities build tracker

The [product brief](home-live-activities-app-prompt.md) defines the requirements and acceptance tests. Check off work once its acceptance criteria are met and record the verification environment. Mark fixture-only behavior, unsigned builds, and live-device results explicitly in the verification log.

## Current state

Phase 2 onboarding and mapping are implemented. The simulator fixture suite and disposable Home Assistant Core integration checks passed. Signed iPhone acceptance still needs a configured OAuth callback domain and a reachable Home Assistant test instance with MFA. Phase 1 physical iPhone acceptance also remains pending.

Phase 3's remote waste slice is implemented and passes its credential-free checks: the versioned contract, the dispatch engine and waste schedule, the private provider, and iPhone device binding and token sync. HA Core 2026.11.0, the integration, and the provider ran together in a network-disabled container with a fixture APNs transport. Nothing has been sent to Apple, and no signed iPhone has received a remote activity. Those checks are open below. See the [remote Live Activity guide](docs/remote-live-activities.md).

Activities other than waste, printer and irrigation can now be defined in Home Assistant's `configuration.yaml` and are drawn by a generic layout, so they need no app release. The provider also ships as a Home Assistant OS local add-on. Both pass their fixture and container checks; neither has run on the live installation or a device. See [custom activities](docs/custom-activities.md).

The **Live Activities** sidebar panel lets Home Assistant administrators configure custom activities, select phones, and preview the rendered iPhone content. Dashboard definitions are saved in Home Assistant storage and run alongside YAML definitions. See the [dashboard guide](docs/custom-activities.md#dashboard).

Next: the signed sandbox run of Phase 3 on a physical iPhone, which needs a paid team with Push Notifications, an APNs key in the provider's secret store, and an approved HA test instance. Phase 4 interactive actions can proceed with fixtures in parallel.

- [x] Generate an Xcode project and shared scheme for the iPhone and iPad scaffold from `project.yml`.
- [x] Build the scaffold unsigned for generic iOS device and simulator destinations with Xcode 27.2.
- [x] Add project instructions, import the product brief, and establish this tracker.

## Phase 0 – Architecture and compatibility

- [x] Verify and record current Apple and Home Assistant documentation. Publish the [compatibility and verification plan](docs/compatibility.md), including the iOS, HA, Xcode, and Swift matrix and ActivityKit limits.
- [x] Publish the [architecture decision record](docs/architecture.md) with the MVP provider choice, connectivity, trust boundaries, credential ownership, and threat model.
- [x] Document all six flows, vertical-slice exit gates, and manual signing steps in the [architecture decision record](docs/architecture.md) and [compatibility plan](docs/compatibility.md).
- [x] Record planning defaults for a personal TestFlight pilot, minimum versions, a self-hosted provider, and household-shared waste acknowledgement.
- [ ] Confirm paid Apple Developer team access, the physical iPhone and iOS version, a developer-controlled HTTPS callback host, and a disposable or approved HA test instance. Confirm the personal TestFlight and shared acknowledgement defaults before their dependent live checks.

## Phase 1 – Native local demo

- [x] Add the WidgetKit target, shared ActivityKit models and design system, authorization status, and foreground local start/update/end controls.
- [x] Build distinct waste, printer, and irrigation layouts for Lock Screen and compact, minimal, and expanded Dynamic Island. Add the offline preview gallery and scenario fixtures.
- [x] Bundle [original container artwork](docs/demo-artwork.md) with symbol fallbacks. Cover combined and bilingual waste types, bin/bag selection, printer job privacy, and irrigation zone/timer states.
- [x] Keep demo intents scoped to locally created fixture activities. Verified the start, update, and end controls across simulator interactions and observed all three types on the simulator Lock Screen.
- [ ] Verify all three local activities on a physical iPhone offline. Confirm that demo controls cannot operate real devices.

## Phase 2 – Home Assistant connection

- [x] Add server onboarding, HTTPS entry and Bonjour discovery, connection health, address preferences, and the authenticated second-address proof integration. Live interoperability is tracked below.
- [x] Implement the browser authorization flow, S256 PKCE, exact callback and state validation, origin-scoped Keychain storage, serialized refresh, reauthorization, and logout.
- [x] Add entity/device selection, targeted REST reads, foreground WebSocket snapshots and reconnection, plus configurable calendar and aggregate-sensor mappings.
- [x] Verify the onboarding screen and the offline Demo tab in the signed simulator build. Run the iOS fixtures and isolated HA Core smoke test. Publish the [setup and acceptance guide](docs/home-assistant-onboarding.md).
- [ ] Optional post-authentication QR pairing. Deferred from the initial connection slice.
- [ ] Verify MFA, refresh and reauthorization against a test HA instance. Confirm that endpoint fallback and redirects never forward credentials to a different server.

## Phase 3 – Remote waste vertical slice

- [x] Implement the HA integration and chosen APNs provider, device binding, sandbox/production routing, and diagnostic states. Publish separate versioned request, storage, and APNs wire schemas with validated fixtures. Fixture and disposable-Core verified. Real APNs signing is unexercised.
- [x] Implement push-to-start and per-activity token registration, rotation and invalid-token cleanup on HA. Scope activity keys to instance and recipient, and cover duplicate, stale and late requests, bounded retries, and expiry.
- [ ] Observe push-to-start and update tokens and relaunch reconciliation on a signed iPhone. The app code compiles and its pure logic is tested; ActivityKit token delivery needs a device.
- [x] Connect waste settings and the schedule to one selected recipient. Combine eligible types, start at 15:00 the day before collection, end at 23:00 in the HA timezone, retain glass/hazardous data, and leave the ordinary reminder intact.
- [ ] Install the provider add-on on Home Assistant OS, run it in `fixture` mode, and connect the integration over `http://127.0.0.1:8443`. Packaging and a local image run are verified; Supervisor build on the device is not. Requires approval before changing the live installation.
- [x] Let the integration define new activities without an app release: a generic `custom` type drawn from fixed blocks, activities defined with HA templates in `configuration.yaml`, a reload action, app capabilities reported at registration, and fallbacks for unknown styles, accents and fields. Fixture and disposable-Core verified.
- [x] Add an admin dashboard to create, edit, preview, enable and delete custom activities, select registered phones, and inspect delivery status.
- [ ] Check the dashboard on the household Home Assistant installation after an approved integration update.
- [ ] Check the custom layouts on a signed iPhone: each style on the Lock Screen and Dynamic Island, light and dark mode, large text, an unknown symbol, and a run that ends with `dismissal: default`.
- [ ] **APNs acceptance.** Send sandbox start, update, and end through the provider with a real key, and record each APNs status. Then repeat in production with a TestFlight build. Requires approval before sending.
- [ ] **Observed device delivery.** On a signed iPhone, confirm the remote lifecycle with the app closed, disabled permission, missing update token, APNs rejection, feature disable, empty and excluded-only schedules, and duplicate or late delivery. Record what the phone showed separately from APNs results.
- [ ] Confirm on a device that ActivityKit decodes `readyBy` as Apple reference-date seconds, as Foundation's default `JSONDecoder` does in the Swift tests.

## Phase 4 – Interactive actions

- [ ] Add intent-backed controls for supported surfaces and a server-side allowlist. Bind commands to the authorized instance, device, and activity. Handle fresh state checks, expiry, duplicate suppression, offline failure, ambiguous timeouts, feedback, and redacted audit records.
- [ ] Implement persistent waste acknowledgement scoped to the collection date and eligible kinds, with configurable update/end behavior and navigation to the waste schedule.
- [ ] Add printer pause/resume and authenticated cancellation confirmation. Add irrigation stop and bounded extension through the configured controls, preserving interlocks and safety limits.
- [ ] Verify locked and unlocked behavior on a physical iPhone, including authentication, duplicate taps, offline failures, ambiguous outcomes, and actual HA state changes.

## Phase 5 – Remote printer and irrigation lifecycle

- [ ] Add configurable printer and irrigation state, progress, time, and action mappings with meaningful event-driven start/update/end handling.
- [ ] Verify concurrent waste, printer, and irrigation activities, meaningful update frequency, and configured behavior for completion, failure, stale state, and expiry.

## Phase 6 – Polish, deployment, and migration

- [ ] Finish the app screens and diagnostics, including registration health, permissions, privacy, logout, device removal, and data deletion.
- [ ] Verify accessibility, Dynamic Type, VoiceOver, contrast, reduced motion, appearance variants, small screens, long labels, and missing assets. Capture real rendered screenshots with secrets redacted.
- [ ] Ship automated checks and credential-free tests, sample configuration, and documentation for signing, TestFlight, client-ID metadata, APNs, HA integration setup/removal, self-hosting, extension points, and backup/rollback.
- [ ] Validate an opt-in and reversible cutover from Companion notifications without duplicate delivery. Verify the rollback path, including revocation and restoring existing automations.

## Cross-phase acceptance coverage

- [ ] Date handling: DST windows and HA-versus-UTC zones are covered by fixtures. A phone in a different time zone from HA is still unchecked.
- [ ] Lifecycle recovery covers HA/provider/app restarts, token rotation, reinstall, user dismissal, expiry, and long-running activities approaching platform limits.
- [ ] Authorization and validation cover access-token expiry during an intent, malformed or oversized payloads, unknown action IDs, cross-device and cross-instance requests, and normal user versus admin configuration.
- [ ] Connectivity covers home-only HA and configured remote access. Live pushes and real device commands are exercised only in explicitly enabled supervised tests.

## Verification log

| Date | Scope | Result |
| --- | --- | --- |
| 2026-12-19 | Live Activities dashboard | Network-disabled Home Assistant Core 2026.11.0 verified sidebar and asset registration, admin authorization, rendered previews with zero dispatches, YAML coexistence, stale-edit rejection, persistence across reload, and fixture start and end on enable and delete. The Core onboarding and waste smoke tests passed. All 76 HA unit tests and all 19 container provider tests passed. Headless Chromium exercised the editor with fixture data at 1280 and 390 CSS pixels, including entity binding, preview, save, read-only YAML, and overflow checks. Household Home Assistant verification remains open. |
| 2026-12-19 | Marketplace package | Home Assistant Core 2026.11.0 validated the Marketplace metadata and installable manifest in a network-disabled container. The relocated integration passed the setup, waste lifecycle, and custom activity smoke tests. Host Python passed all 76 HA tests and 14 provider tests, with 5 provider tests skipped without aiohttp. Installing from the Marketplace UI with a connected GitHub account remains to be verified. |
| 2026-12-19 | Integration setup from the GitHub guide | The network-disabled Core 2026.11.0 smoke test copied the integration into a fresh configuration directory, opened the user config flow, and created an entry. Updated the guide to require copying and restarting before opening setup and to point readers to System Logs if setup is unavailable. |
| 2026-12-19 | GitHub installation guide | Verified the manual copy path from a Git archive into a temporary HA configuration directory, the README’s relative links, and the integration manifest’s link to the installation section. |
| 2026-12-19 | Local washer lifecycle and simulator | Disposable HA Core 2026.11.0 and the fixture provider captured start (20%, Washing), update (80%, Spinning), and end with default dismissal. After decoding the captured content states, a temporary local ActivityKit replay on the Home Live Activities QA simulator (iOS 27.2) displayed the start on the Lock Screen, the update in compact Dynamic Island, and retained the final card on the Lock Screen. Xcode’s `simctl push` supports app notifications only. The replay exercised local rendering. OAuth sign-in, APNs delivery, and physical iPhone acceptance remain open. The 19 iOS, 76 HA, and 19 container provider tests passed. |
| 2026-12-19 | SwiftUI scaffold | Unsigned device and simulator builds passed on Xcode 27.2. Simulator service unavailable for a launch check. |
| 2026-12-19 | Phase 0 | Checked official Apple and HA references and inspected local Xcode 27.2, iOS SDK 27.2, Swift 6.4.2, and XcodeGen 2.46.0. Published the ADR, compatibility matrix, and verification plan. Signed device, live HA, and APNs acceptance are pending. |
| 2026-12-19 | Phase 1 offline demo | Unsigned device and simulator builds passed. Installed on iPhone 18 Pro simulator, iOS 27.2. Observed all three activities on its Lock Screen, confirmed combined waste assets and bilingual labels, and exercised local start, update, and end. The demo has no HA or APNs transport. Physical-device and hardware Dynamic Island acceptance are pending. |
| 2026-12-19 | Phase 2 onboarding | iOS device build and ad hoc signed simulator build passed. Checked the onboarding screen, missing OAuth configuration feedback, and the offline Demo tab on iPhone 18 Pro Simulator. Nine iOS fixture tests and two Python proof tests passed. Disposable HA Core 2026.11.0 verified OAuth metadata, refresh/revocation, authenticated REST, same-installation proof and rejected cross-user proof, and WebSocket snapshot/update/removal. Signed browser callback and MFA across live HTTPS addresses are pending. |
| 2026-12-19 | TestFlight readiness | Matched the 3D Rooms release setup: team in `project.yml`, shared version and build numbers, `ITSAppUsesNonExemptEncryption = NO`. Added the push entitlement, a UserDefaults privacy manifest, and App Store export options. Release archive and App Store Connect export passed on Xcode 27.2, and the distribution entitlements show `aps-environment = production`. Nine iOS fixture tests passed on iPhone 18 Pro Simulator. Not yet uploaded: the App Store Connect app record, the OAuth `Local.xcconfig`, and an installed TestFlight build are pending. |
| 2026-12-19 | Phase 3 contract, engine, schedule | Host Python 3.10: 53 tests passed, covering request validation, schema-validated and byte-checked fixtures, storage migration, scheduling across DST and time zones, combined and excluded-only days, duplicates, stale and late updates, token rotation and invalid-token cleanup, bounded retries, ambiguous starts, expiry, and device removal. Fixture-only. |
| 2026-12-19 | Phase 3 provider | Host: 7 APNs tests passed, including ES256 token signing with a generated key. HA Core 2026.11.0 container with networking disabled: 12 provider tests passed, including service authentication, replay suppression, rate limiting, and size limits. The fixture transport never contacts Apple. |
| 2026-12-19 | Phase 3 end-to-end, disposable HA Core | HA Core 2026.11.0 container with networking disabled, integration plus provider on loopback with fixture APNs. Verified owner-scoped registration, non-admin waste configuration refused, one combined bio+paper start with glass excluded, no duplicate on reconcile, a schedule-driven update, persistence across reload, end on disable, a late update rejected, no restart of a finished collection, and redacted diagnostics. The Phase 2 Core smoke still passed. Hassfest reports only the missing `documentation` URL. |
| 2026-12-19 | Phase 3 iOS | Xcode 27.2, iPhone 18 Pro Simulator, iOS 27.2, unsigned: 17 tests passed, including decoding the published APNs examples into `HomeActivity` and a byte-identical content-state round trip. Unsigned generic device build passed with no warnings. No simulator launch check this session because simulator access was not granted. No APNs request was sent and no device delivery was observed. |
| 2026-12-19 | Phase 3 signing alignment | Kept the TestFlight entitlement setup: push stays in `Config/App.entitlements`, and `Local.example.xcconfig` selects `AssociatedDomains.entitlements` through `HA_APP_ENTITLEMENTS`. Regenerated the project. Unsigned device build passed with no warnings, and the built Info.plist reports `HAAPNsEnvironment = development` for Debug. 17 iOS tests, 53 HA tests, and 12 provider tests (5 skipped without aiohttp on the host) passed again. |
| 2026-12-19 | Phase 3 provider add-on | Packaged `provider/` as a Home Assistant OS local add-on: host network, loopback only, `fixture` by default, options validated before start, token written to a 0600 file, root dropped to uid 10001 after secrets are read. Host: 19 provider tests passed (5 skipped without aiohttp). Image built locally from the add-on Dockerfile and run with networking disabled and a generated options file: all 19 provider tests passed inside it, the server ran as uid 10001, health returned 200 with the token and 401 without it, and an empty dispatch returned 400. Not yet installed on a Home Assistant OS device. |
| 2026-12-19 | Custom activities | Host Python 3.10: 76 HA tests passed, 23 of them new for definitions, rendering fallbacks, timer drift, throttling, runs, dismissal, max hours, older apps and schemas; 19 provider tests passed (5 skipped without aiohttp). HA Core 2026.11.0 container with networking disabled: `run_custom_smoke.py` passed with fixture APNs requests start, update, update, end. It checked that only the phone that reports `custom` gets the activity, the real 10 s update throttle, restart without resending, an invalid reload leaving the activity running, a reload with `enabled: false`, and redacted diagnostics. The Phase 2 and Phase 3 smoke tests and all 76 HA and 19 provider tests also passed in the container. Xcode 27.2, iPhone 18 Pro Simulator: 19 iOS tests passed, including decoding `examples/apns/custom-*.json` and fallbacks for unknown styles, accents and fields; unsigned device build with no warnings. hassfest still reports only the missing `documentation` URL. Not yet seen on a device. |
