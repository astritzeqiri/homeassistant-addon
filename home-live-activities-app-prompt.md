# Build a custom Home Assistant Live Activities iPhone app

## How to use this prompt

Copy this entire document into an AI coding assistant on a development machine, ideally a Mac with current Xcode. Ask it to execute the phases in order. This is a product specification and implementation prompt, not a finished application.

This document is intentionally suitable for public sharing. It contains no real server address, access tokens, APNs credentials, device names, or account details. Example domains, entity IDs, action names, bundle identifiers, and API routes are proposed placeholders, not existing resources.

---

## Design decision that overrides the sections below

The integration designs and runs every Live Activity; the app does not know what any activity means. Where later sections describe app-side waste, printer or irrigation layouts, typed payloads, entity or calendar mappings in the app, or bundled bin artwork, read them as activities that Home Assistant builds from generic layout blocks, with presets for those cases. The app draws whatever blocks it receives, sends button presses back by ID, and needs a release only for a new kind of block. See `docs/custom-activities.md`.

## Your role and delivery expectations

Act as a senior iOS engineer, Home Assistant integration developer, backend engineer, and interaction designer. Build a maintainable personal iPhone app for beautifully designed, interactive Home Assistant Live Activities.

Use native SwiftUI, ActivityKit, WidgetKit, App Intents, Swift concurrency, and supported Home Assistant APIs. Do not fork the Home Assistant Companion app. Do not build a web view wrapper and call it a native Live Activity.

First inspect the development environment and applicable repository instructions. Verify current Apple and Home Assistant documentation. Produce an architecture decision record, a compatibility matrix, and a short phased implementation plan before editing files. Ask for approval before modifying a live Home Assistant installation, sending notifications, executing device actions, or deploying infrastructure.

Implement working vertical slices rather than an enormous collection of unconnected stubs. Distinguish:

- Implemented, built, and tested.
- Implemented but not runnable in the available environment.
- Mock-only behavior.
- Features requiring Apple signing, credentials, hardware, or manual setup.

Never claim a push was delivered merely because APNs accepted it, or that a device obeyed an action merely because Home Assistant accepted the service call.

## 1. Product goals

Build an app with:

1. Easy Home Assistant onboarding through its supported authorization flow.
2. User-selectable entities, scripts, devices, and activity types.
3. Distinct, polished Live Activity designs for waste collection, a 3D printer, and irrigation.
4. Lock Screen and Dynamic Island presentations.
5. Real container images for waste collection.
6. Interactive buttons that perform explicitly configured Home Assistant actions.
7. Reliable automatic start, update, and end behavior even when the app is not open, within Apple's restrictions.
8. Clear settings, diagnostics, revocation, and failure handling.
9. A useful offline demo mode that requires neither Home Assistant nor APNs.

Optimize for a small household first. Architect for multiple phones and multiple HA instances, but do not turn the MVP into a multi-tenant SaaS platform.

## 2. Existing behavior to preserve conceptually

The current installation already uses the official HA Companion app's Live Activities:

- Home Assistant automations call `notify.mobile_app_<device>`.
- Nested notification data contains `live_update: true`.
- A stable `tag` identifies an activity; repeated messages with that tag update it.
- `message: clear_notification`, with the same tag, ends it.
- Printer activities show job state, progress, and remaining time.
- Irrigation activities show watering state and remaining time.
- Per-feature enable toggles exist; the existing setup also has a recipient selector.
- Definitions are organized in a YAML package called `live_activities.yaml`.

The waste activity currently:

- Starts at 15:00, in the HA instance's local timezone, on the day before an eligible collection.
- Ends/clears at 23:00.
- Goes to one selected phone.
- Combines multiple waste types for the same collection day into one activity.
- Covers bio waste, other/residual waste, paper, and mixed packaging.
- Excludes glass and hazardous waste from the active reminder experience without deleting their calendar data.
- Has its own enable/disable toggle.
- Leaves the separate ordinary waste reminder intact.
- Opens the waste dashboard when tapped.

An existing dashboard source can expose an aggregate template sensor with a `pickups` attribute mapping waste types to the next ISO date. Alternatively, calendars can be queried with `calendar.get_events`. Make both mappings configurable; do not assume any private entity ID exists.

**Important:** this custom app cannot receive notifications addressed to the official Companion app's bundle ID. It needs its own ActivityKit registration, push tokens, signing configuration, APNs provider, and HA-facing delivery adapter.

Preserve the familiar start/update/end/tag mental model, but implement it through our own documented integration contract. Do not reuse the official Companion app's push infrastructure without an explicitly supported arrangement.

## 3. Architecture: recommend and implement the simplest reliable option

Present an explicit comparison of:

### A. Recommended personal/self-hosted architecture

- Native iPhone app for onboarding, configuration, local state, ActivityKit, App Intents, and foreground HA connectivity.
- A small HA custom integration, provisionally `home_live_activities`, for device registration, activity dispatch actions, configuration, and diagnostics.
- A self-hosted APNs provider process, preferably packaged as an optional Home Assistant app/add-on or Docker container.
- HA integration communicates with the provider over a protected local connection.
- APNs provider only needs APNs credentials and authorized dispatch metadata; it should not need a user's HA refresh token.
- The phone's action intents call authenticated HA endpoints directly whenever possible.

Consider whether the HA integration can safely send APNs directly using a maintained async HTTP/2-capable client. If this eliminates a separate service without blocking HA's event loop or increasing maintenance risk, explain that alternative and choose deliberately. Do not implement both providers in the MVP.

### B. Optional hosted relay

Only if there is a concrete benefit, explain a hosted APNs relay with authenticated instance/device binding, revocation, rate limits, privacy boundaries, and minimal retained data. No arbitrary public send endpoint.

### Required connectivity distinction

Automatic HA-to-phone Live Activity pushes do not inherently require opening HA inbound to the internet: HA/the provider can make outbound APNs connections. However, the app must be able to reach HA for initial registration, token synchronization, refreshing configuration, and action-button commands.

Document home Wi-Fi, HA Cloud, a properly secured HTTPS reverse proxy, and VPN-based connectivity. Do not recommend exposing a new unauthenticated HA endpoint or putting tokens into public URLs.

Do not rely on an always-open iOS WebSocket, a background polling loop, silent pushes alone, or a permanent background task to keep activities current.

Provide sequence diagrams for:

1. Onboarding and authorization.
2. Device and push-token registration.
3. Automatic remote start and update-token association.
4. Update and end.
5. User presses a Live Activity button.
6. Logout, device removal, and credential revocation.

## 4. Easy and correct Home Assistant connection

### Onboarding

Implement:

1. Optional Bonjour/mDNS discovery, with required iOS local-network permissions.
2. Manual URL entry as a dependable fallback.
3. Internal and optional external URLs for the same server.
4. Clear identity verification when choosing or switching endpoints.
5. A browser-based login using `ASWebAuthenticationSession`, preserving HA's supported authentication and MFA.
6. A connection test and an understandable status screen.
7. An optional short-lived QR pairing experience after the normal authenticated trust relationship exists. QR data must not contain a reusable administrator token.

Use HA's supported OAuth 2/IndieAuth-style authorization-code flow. Current documentation describes `/auth/authorize`, `/auth/token`, discovery metadata, and PKCE with S256. Require PKCE for the native app and cryptographically random, verified `state`. Recheck support against the minimum HA version; if older servers lack a required security feature, show a clear compatibility error instead of silently weakening authentication.

Use a real developer-controlled HTTPS client ID website/metadata document and a properly declared callback. Explain HA's client-ID/redirect-URI rules, including custom-scheme declaration or universal links. Do not assume an arbitrary app scheme automatically works. Do not embed a client secret in a public native client.

Exchange the authorization code, store the refresh token securely, refresh access tokens before expiry, and serialize concurrent refresh attempts. On a 401/auth-invalid response, refresh once where appropriate; avoid infinite loops. Explain expiry, revocation, and reauthorization.

Store secrets in Keychain, not UserDefaults, source code, assets, logs, or analytics. Select Keychain accessibility deliberately for intended background intents versus locked-device behavior. Keep the widget extension free of HA credentials unless a proven feature requires tightly scoped sharing.

### Runtime APIs

- REST with a bearer access token, such as `/api/states`, `/api/services`, and `/api/services/<domain>/<service>`.
- WebSocket `/api/websocket`, authenticated using the documented auth message.
- Foreground entity subscriptions and targeted reads, with exponential reconnect backoff and jitter.
- Restore a fresh state snapshot after reconnection; discard stale assumptions.
- Query calendar events through a supported service-response mechanism; do not pretend the calendar entity's next-event attributes contain its entire schedule.
- Use HA entity/device/area APIs; never read `.storage/` or internal databases.

Do not send an access token to an unverified server during automatic local/remote fallback. Treat redirects carefully, prevent credential forwarding across unrelated hosts, and verify that configured URLs represent the same trusted installation.

Use HTTPS outside a deliberately configured local-development scenario. Never disable TLS verification globally. Surface certificate and captive-portal failures clearly.

Explain the limits of HA's actual authorization model. Hiding an action in the UI is not a security boundary, and a standard HA access token is not automatically restricted to the entity IDs selected in this app.

## 5. ActivityKit and APNs lifecycle

Choose and justify minimum iOS/HA versions and Xcode/Swift versions. Interactive Live Activities and remote push-to-start have different availability requirements; gate each feature correctly. A practical baseline is iOS 17.2 or newer for push-to-start, with compatibility checked against current documentation.

Implement:

- Activity authorization checks and clear user instructions.
- `NSSupportsLiveActivities` and the required signing/capabilities.
- Push-to-start token observation and registration.
- Per-activity update-token observation and rotation.
- Reconciliation with existing `Activity.activities` after relaunch.
- Handling user-ended, system-ended, dismissed, stale, and expired activities.
- Correct APNs sandbox versus production routing.
- HTTP/2 APNs delivery with appropriate provider authentication.
- `apns-push-type: liveactivity` and the correct bundle-derived topic.
- Correct start/update/end event payloads, timestamps, attributes type, final content state, stale dates, dismissal dates, and platform-specific token options.
- An idempotent mapping between a business activity key and ActivityKit activity IDs.
- Bounded handling of start-to-update token synchronization races.
- Minimal payloads that fit Apple's applicable size limits; do not embed images.
- Backoff for transient APNs failures; invalid-token removal and no blind retries of permanent failures.
- Coalesced, meaningful updates rather than per-second pushes.

Keep APNs signing keys server-side. Do not include an APNs provider key in the iPhone app. Never print real device tokens, signing keys, refresh tokens, or authorization headers in diagnostics.

Treat push acceptance as acceptance, not proof of on-screen delivery. Expose bounded diagnostic states such as registered, accepted by provider, APNs rejected, awaiting update token, expired, and device confirmation observed.

### Platform limits must be explicit

- Live Activities have a limited active lifetime, normally up to eight hours under current rules. Recheck exact limits for the targeted OS; distinguish active lifetime from post-end Lock Screen retention.
- The existing 15:00–23:00 waste window is intentional. Do not promise continuous display through the next morning.
- Do not repeatedly restart activities to circumvent Apple limits or consume push-to-start budgets.
- Explain throttling, unreliable network delivery, reboot/reinstall effects, permission changes, and platform behavior after force-quit. Do not promise guaranteed delivery in every state.
- The Live Activity rendering extension cannot perform arbitrary network requests. State and image assets must already be available when it renders.
- Foreground app updates and supported App Intent execution are separate from the rendering extension's restrictions.
- Use local timer rendering where useful; do not send countdown ticks over APNs.
- Explain the difference between native APNs relevance scoring and any normalized field used by our compatibility API; do not copy Companion-app field conventions blindly.

## 6. A small versioned integration contract

Design a stable HA-facing action API, for example:

- `home_live_activities.start`
- `home_live_activities.update`
- `home_live_activities.end`

These are proposed custom integration actions, not built-in HA actions. If choosing a notify adapter instead, define its exact behavior and provisioning, and explain the tradeoff.

Example conceptual start request:

```json
{
  "device_id": "<registered-device-id>",
  "activity_key": "waste:<collection-date>",
  "activity_type": "waste",
  "schema_version": 1,
  "content": {
    "collection_date": "<YYYY-MM-DD>",
    "ready_by_local_time": "06:00",
    "time_zone": "<HA-time-zone>",
    "items": [
      {
        "kind": "bio",
        "name_en": "Bio waste",
        "name_sl": "Biološki odpadki",
        "container_description": "Brown bin",
        "asset_key": "bin_bio"
      }
    ]
  },
  "actions": [
    {"action_id": "waste.mark_out", "label": "Bins are out"}
  ]
}
```

Define separate request, persisted state, and APNs wire schemas. The conceptual example above must not be sent verbatim to APNs. Supply actual validated APNs examples matching the Swift models.

Include schema validation, payload/version compatibility, timezone semantics, UTC timestamps where appropriate, request IDs, expiry, server/device ownership checks, duplicate suppression, and migrations.

Business keys, APNs tokens, and ActivityKit IDs are different identifiers. Scope keys by HA instance and recipient. Never confuse phone device IDs with HA entity IDs.

An activity update must not reopen an ended activity. A late retry must not resurrect yesterday's waste reminder.

Provide a compatibility mapping:

| Existing concept | New implementation |
|---|---|
| `notify.mobile_app_<device>` | New integration's registered recipient |
| Stable `tag` | Scoped business activity key |
| `live_update: true` | Explicit typed start/update |
| `clear_notification` | Explicit end with dismissal policy |
| Per-feature toggle | Configured enable flag |
| Recipient selector | Configured device selection |
| Companion fixed layout | Our SwiftUI type-specific layout |

Preserve existing working automations until a single new activity has been validated. Avoid duplicate old/new notifications by giving migration an explicit, reversible cutover step.

## 7. Interactive buttons: real Home Assistant actions

Use SwiftUI intent-backed buttons and, where appropriate, toggles with `LiveActivityIntent`. Put implementations in the correct app/extension targets and verify current App Intents runtime behavior.

Buttons belong in supported Lock Screen and expanded Dynamic Island layouts. Compact/minimal presentations should use appropriate indicators and links; do not promise full buttons there.

**Locked-device behavior:** verify Apple's surface-specific rules. Current guidance says interactive widget/Live Activity buttons require authentication/unlocking on a locked device. Do not claim `.alwaysAllowed` overrides that. Explain and test authentication policies, foreground continuation, and cases that must open the app.

### Action architecture

- Activities carry stable, harmless identifiers, not credentials or arbitrary executable HA service definitions.
- The app resolves an action ID against its trusted configuration and the integration's server-side allowlist.
- Bind actions to the correct authenticated user, HA instance, registered device, and activity.
- Re-read relevant HA state before acting.
- Reject expired, revoked, mismatched, or unsupported requests.
- Use a command/request ID to suppress repeated execution.
- Show pending/success/failure/stale feedback.
- Confirm outcomes through state updates when available.
- Do not replay a queued physical-device action after the phone returns online.
- After an ambiguous timeout, reconcile before offering or sending a retry.
- The authoritative HA state wins over optimistic UI.
- Provide bounded, credential-redacted audit records.

Prefer simple, explicit HA scripts for curated operations when these are safer than arbitrary service composition. Discover and validate available actions at configuration time. A user-configurable action picker should expose only deliberately selected supported actions.

### Example actions

**Waste**

- `Bins are out`: mark this collection's eligible items as prepared, then end or update the activity according to a user setting.
- Optional `Open schedule`: navigation, not a server action.
- Persist acknowledgement keyed to instance + collection date + waste types. Do not accidentally suppress future weeks or other household phones.
- State whether acknowledgement is per-person or shared; make the choice explicit.
- This acknowledgement state does not exist just because we draw a button. Implement a small HA-side data model or explicitly approved helpers/scripts; preserve it across restarts.

**3D printer**

- Pause only if running.
- Resume only if paused and supported.
- Stop/cancel requires a destructive-action confirmation in a supported authenticated app flow. Do not offer a one-tap destructive Lock Screen button.
- Do not assume every printer integration supports the same services.

**Irrigation**

- Stop watering via the actual configured watering-control script/service, not just by cancelling a visual countdown timer.
- Extend by a configured bounded duration, such as five minutes, only when active.
- Preserve existing safety timeouts, interlocks, and maximum watering duration.
- If an extension request times out after transmission, reconcile the end time before retrying so the duration is not added twice.

Do not add security-sensitive lock/alarm/garage operations by default. Any future support requires a separate threat model, authorization, and confirmation design.

## 8. Visual design requirements

Make the experience look like a thoughtfully designed native app, not a debug notification with several concatenated strings.

### Shared design language

- Readable typography and clear hierarchy.
- Restrained colors, consistent spacing, rounded image treatments, subtle depth.
- Support light/dark appearance and tinted/system presentations where applicable.
- Accessible contrast, VoiceOver labels, Dynamic Type, and reduced motion.
- Avoid communicating state through color alone.
- Compact, minimal, expanded Dynamic Island, and Lock Screen layouts.
- Keep device-size and system-height limits in mind; do not truncate essential instructions or action labels.
- No excessive animations or pretending the Lock Screen is a continuously animated app.

Build a shared design-system module, but use type-specific layouts rather than forcing everything into one generic card. Activities beyond waste, printer and irrigation are defined in Home Assistant and use one generic block-based layout (decided 2026-12-19; see `docs/custom-activities.md`).

### Waste design

All interface copy is English. Only the waste type is bilingual.

Use these mappings:

| Kind | English / Slovenian name | Container description |
|---|---|---|
| Bio | Bio waste / Biološki odpadki | Brown bin |
| Residual | Other waste / Ostali odpadki | Black bin |
| Paper | Paper / Papir | Green bin |
| Packaging | Mixed packaging / Mešana embalaža | Yellow-lid bin, or collection bag if configured |

Paper is identified primarily as the **green bin**, even though catalogue photos show a red lid. Packaging collection may use bags locally: offer a selectable bin/bag asset rather than assuming every household uses a wheelie bin.

Source catalogue:
https://www.saubermacher-komunala.si/upload/files/katalog_prodajnih_izdelkov.pdf

Page 4 shows container photos; page 10 shows bags. Treat these as reference material. Review licensing/permission before bundling supplier photos in a distributed app. Preserve attribution as required, or substitute user-supplied/licensed illustrations.

Use bundled assets in the app/widget asset catalogs for reliability. If supporting user-provided remote assets later, download and validate them outside the rendering extension, cache them in the appropriate shared container, and always have a bundled fallback.

Never try to load a live network image directly inside the Live Activity rendering view. Never put base64 photos or private authenticated image URLs into APNs content state.

Suggested hierarchy:

```text
WASTE COLLECTION                         TOMORROW

[Brown container image]   Bio waste
                          Biološki odpadki
                          Brown bin

Put out tonight · Ready by 06:00

[ Bins are out ]                         [ Open ]
```

For combined pickups, show two clear container images and labels. For more items, use a compact count/summary and open the detailed app screen. Do not hide a second container behind a countdown.

Use amber for an upcoming reminder, green for acknowledged/prepared, and an appropriate warning for stale information. Preserve recognizability of each container's actual color.

Glass and hazardous waste stay supported in the data model but are disabled in the default visible/reminder configuration.

### Printer design

- Printer image or a licensed illustrative asset.
- Job name, current stage, clear progress, estimated finish.
- Pause/resume action appropriate to state; open details.
- Distinguish preparing, printing, paused, failed, and complete.
- Keep essential content visible while showing a timer.
- Do not expose private job names on the Lock Screen without a configurable privacy setting.

### Irrigation design

- Watering/zone icon or image, current zone, estimated finish/remaining time.
- Stop and bounded extend buttons.
- Obvious inactive/paused/error states.
- No timer-only presentation that hides which equipment is running.

## 9. App screens

Provide:

1. Welcome, demo mode, and connection onboarding.
2. Server list and connection health.
3. Activity overview and active/inactive/stale states.
4. Waste configuration: calendar/sensor mapping, enabled kinds, names, bin/bag choice, start/end times, recipients, acknowledgements.
5. Printer configuration: state/progress/time mappings and allowed actions.
6. Irrigation configuration: timer/state mappings, real control scripts, limits, and allowed actions.
7. Live preview gallery showing normal, upcoming, paused, stale, failed, acknowledged, and combined scenarios.
8. Device/push registration health and permission status.
9. Privacy controls, logout, device removal, and data deletion.

Allow changing presentation copy without rewriting automation YAML. Keep core event logic and source-of-truth ownership documented.

Do not silently edit HA automations during onboarding. Offer a reviewed integration setup or clearly labeled sample YAML to apply with user approval.

## 10. Repository and engineering expectations

Propose a structure such as:

```text
ios/
  HomeLiveActivities/
  HomeLiveActivitiesWidgets/
  Shared/
  Tests/
homeassistant/
  custom_components/home_live_activities/
provider/                       # If separate provider chosen
schemas/
examples/
docs/
```

Use:

- Typed Codable models, explicit schema versions, and safe parsing.
- Dependency injection and mockable HA/APNs clients.
- Actors or another deliberate concurrency model for auth refresh, activity registry, and action execution.
- Bounded persistence and task lifetimes.
- Structured logs with privacy redaction.
- Automated format/lint/build checks.
- Tests that run without HA or APNs credentials by default.
- Configuration examples with placeholders only.

No secrets in Git, example payloads, CI artifacts, crash reports, or screenshots. Provide an example environment/config file with variable names but no live values.

For the HA integration, use current async APIs, supported config flows, unload behavior, options, diagnostics, and storage helpers. Never block HA's event loop. Explain installation/restart requirements and how to remove the integration cleanly.

## 11. Implementation phases and acceptance tests

### Phase 0 — Architecture and compatibility

Deliver the diagrams, threat model, supported version matrix, credential ownership table, and a minimal vertical-slice plan. Identify manual Apple steps early.

### Phase 1 — Native local demo

Build all three layouts using fixtures. Start/update/end a local Live Activity from the foreground app. Include preview variants for every supported presentation.

Acceptance: a real iPhone can display all three types with no HA connection; demo controls cannot operate real devices.

### Phase 2 — HA connection

Implement authorization, secure storage, entity mapping, targeted state reads, foreground subscriptions, reconnect, logout, and local/remote switching.

Acceptance: MFA works through HA's login; token refresh works; revoked credentials cause reauthorization; credentials never reach a different server during fallback.

### Phase 3 — Remote waste vertical slice

Add the integration/provider, registered device binding, push-to-start, update tokens, and scheduled waste delivery.

Acceptance:

- When an eligible collection is tomorrow, one activity starts at 15:00 in the HA timezone.
- Two collected types appear together, without duplicates.
- At 23:00 it is ended with the intended dismissal policy.
- No reminder for an empty calendar, glass-only day, or hazardous-only day.
- Turning the feature off prevents starts and ends its own active activity.
- Repeated delivery does not create duplicates.
- A stale or late update does not restart an ended activity.
- The app does not need to be open for the supported remote-start path.
- Disabled permission, missing update token, and APNs rejection are diagnosed honestly.

### Phase 4 — Interactive actions

Implement the waste acknowledgement first, then printer pause/resume and irrigation stop/extend.

Acceptance:

- Real-device tests cover locked and unlocked phone behavior.
- Authentication/confirmation requirements are respected.
- Buttons target only the configured installation and authorized device.
- Double taps/retries do not duplicate physical actions.
- Offline button presses fail clearly and are not executed hours later.
- Network timeout after command transmission is treated as uncertain until reconciled.
- Stop-watering controls the actual irrigation, not just the displayed timer.
- Printer cancellation opens an authenticated confirmation flow.

### Phase 5 — Printer and irrigation remote lifecycle

Use meaningful events/progress steps rather than rapid polling. Ensure completion and error states terminate or persist according to explicit settings.

### Phase 6 — Polish, deployment, and migration

Deliver accessibility checks, screenshots from real rendered views, small-screen tests, provisioning/TestFlight steps, backup/rollback instructions, and an opt-in migration from existing Companion notifications.

### Required additional tests

- DST transitions, calendar dates versus timestamps, and a phone in a different timezone.
- Restarted HA/provider/app, expired activities, APNs token rotation, reinstall, user dismissal.
- Access-token expiry during an App Intent.
- Malformed payloads, unknown action IDs, cross-device/cross-instance requests, excessive content size.
- Concurrent printer and irrigation activities, and a waste reminder.
- Home-only connectivity versus reachable remote HA.
- Missing/corrupt image assets and long bilingual labels.
- Normal users versus administrator-only configuration.
- Long-running activities approaching platform limits without restart loops.

Automated tests must not send real pushes or operate devices unless explicitly enabled as supervised integration tests.

## 12. Deployment and documentation deliverables

Produce:

- A working Xcode project with app and widget targets.
- HA integration and one chosen APNs provider implementation.
- Buildable sample configuration and versioned payload fixtures.
- Clear manual setup guide for a Mac, current Xcode, a physical iPhone, Apple Developer membership, bundle IDs, signing, APNs credentials, and TestFlight.
- Explanation of free personal signing limitations versus reliable long-term distribution/push requirements.
- A small developer-controlled client-ID website/metadata setup guide for HA auth callbacks.
- Local-development instructions and a safe production/self-hosting path.
- Configuration and diagnostics screenshots with secrets redacted.
- Action mapping documentation and extension points for future activity types.
- Rollback: stop new activities, revoke tokens/remove device bindings, disable the new integration, and restore the old notification path without losing its definitions.

Explain which parts can be developed on a non-Mac machine and which require Xcode/signing/Apple hardware. If this coding environment lacks those prerequisites, implement testable components but explicitly leave Apple build/device verification pending.

## 13. Authoritative references to verify before implementation

- Apple ActivityKit:
  https://developer.apple.com/documentation/activitykit
- Displaying live data with Live Activities:
  https://developer.apple.com/documentation/activitykit/displaying-live-data-with-live-activities
- Starting and updating via ActivityKit push notifications:
  https://developer.apple.com/documentation/activitykit/starting-and-updating-live-activities-with-activitykit-push-notifications
- Adding interactivity to widgets and Live Activities:
  https://developer.apple.com/documentation/widgetkit/adding-interactivity-to-widgets-and-live-activities
- LiveActivityIntent:
  https://developer.apple.com/documentation/appintents/liveactivityintent
- App Intent authentication policies:
  https://developer.apple.com/documentation/appintents/intentauthenticationpolicy
- Home Assistant auth API:
  https://developers.home-assistant.io/docs/auth_api/
- Home Assistant REST API:
  https://developers.home-assistant.io/docs/api/rest/
- Home Assistant WebSocket API:
  https://developers.home-assistant.io/docs/api/websocket/
- Developing HA integrations:
  https://developers.home-assistant.io/docs/creating_component_index/
- Current official Companion Live Activity behavior, for compatibility understanding:
  https://companion.home-assistant.io/docs/notifications/live-activities/

Some documentation URLs may redirect as projects reorganize. Follow authoritative redirects, record the versions actually used, and distinguish native Apple capabilities from the official Companion app's current configurable fields.

## Start here

Begin by reporting the available development environment and asking only for the choices that materially affect the architecture:

1. Is a Mac/current Xcode and Apple Developer membership available?
2. Is the first deployment personal/TestFlight or intended for the App Store?
3. Which supported HA/iOS versions must be targeted?
4. Should the APNs provider be self-hosted with Home Assistant? Prefer yes for this personal app.
5. Should waste acknowledgement be shared across the household or per-person?

Do not ask for raw passwords, HA tokens, APNs private keys, or other credentials in chat. Explain the appropriate secure setup UI or local secret store when needed.

Then propose the architecture and implement Phase 1 first. Keep each subsequent step small, runnable, and verifiable.
