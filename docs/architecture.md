# ADR 001 – Home Assistant Live Activities

**Decision date** December 19, 2026  
**Status** Adopted for the MVP plan. Household deployment details and live acceptance remain pending. See the [product brief](../home-live-activities-app-prompt.md) and [compatibility plan](compatibility.md).

## Decision

Build a native SwiftUI app and a WidgetKit extension, backed by a `home_live_activities` HA custom integration and a **single self-hosted APNs provider**. Ship the provider as a private Docker service first. On Home Assistant OS it is an add-on that the integration installs, configures, starts and health-checks through Supervisor, from this repository's add-on repository (see [managed provider setup](#managed-provider-setup)). Target one household and personal development signing followed by internal TestFlight. The model scopes data by HA installation and recipient so it can accommodate more phones later.

| Delivery option | Tradeoff | Decision |
| --- | --- | --- |
| HA integration sends APNs directly | An async HTTP/2 client such as HTTPX can do this without blocking HA's event loop when connection and signing lifetimes are managed correctly. It saves a service, but introduces APNs signing credentials and the APNs dependency stack into HA Core. | Keep one provider outside HA Core to isolate the signing key and transport dependencies. [HTTPX HTTP/2](https://www.python-httpx.org/http2/), [HA integration security](https://contributors.home-assistant.io/security/guides/integrations/) |
| Private provider alongside HA | Adds a small deployment and a protected link. The provider can restart independently, and HA can retain authoritative state and retry scheduling. | Use a small async Python service with a pooled HTTPX HTTP/2 client and an established JOSE library. Require HTTP/2 for APNs connections. Use one fixed app topic and environment per provider configuration. [HTTPX async API](https://www.python-httpx.org/async/), [APNs requests](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns) |
| Hosted relay | Useful if a managed operator eventually needs to handle APNs credentials and delivery for many homes. It would add an external trust boundary and recurring operations. | Defer. Any future relay would require authenticated instance/device binding, revocation, per-instance quotas and rate limits, minimal retention, and a typed dispatch API. |

## Components and ownership

| Component | Responsibilities |
| --- | --- |
| iOS app | Browser onboarding, trusted endpoint profiles, Keychain, foreground HA reads and subscriptions, device registration and token synchronization, local demo, app-process intents, and reconciliation with `Activity.activities`. Use Swift concurrency to serialize OAuth refresh and app registration state. |
| WidgetKit extension and shared Swift sources | `ActivityAttributes` keyed by template, a versioned `ContentState` holding a view of layout blocks, one generic renderer, local timers, safe deep links, and SF Symbols only. The app knows no activity domains. Intent types can be shared across targets, with HA execution in the host app process. |
| HA integration | Admin setup and options, identity and device binding, validated dispatch/command actions, activity design (templates, calendars, buttons, presets) and scheduling, authoritative button outcomes, a durable dispatch queue and activity registry, retention, and redacted diagnostics. Use async config entries, lifecycle cleanup, HA storage helpers and supported registries. |
| Notification extension | Runs for notifications with a picture or buttons. It registers the buttons and downloads the picture from the sending installation's verified addresses, which the host app shares through the App Group, or from a full `https://` address. It holds no credentials: Home Assistant signs the picture's address for 15 minutes. It never forwards a signed address to another origin. |
| APNs provider | Authenticate HA on a private HTTPS endpoint with a rotated service credential. Validate the dispatch envelope, enforce the configured topic/environment, bound request size and rate, hold the APNs signing key, and return a classified APNs result. Keep token and payload handling transient. |

Keep `project.yml` and the existing app target at the project root. Add the widget target, shared Swift contracts and fixtures, `custom_components/home_live_activities/`, `provider/`, `schemas/`, and `examples/` as their slices land. Keep signing and configuration examples free of live values. Use typed Codable models, injectable transports and clocks, and an isolated test harness. [HA config entries](https://contributors.home-assistant.io/core/integrations/config-entries/), [HA diagnostics](https://contributors.home-assistant.io/core/integrations/diagnostics/), [WidgetKit intents](https://developer.apple.com/documentation/widgetkit/adding-interactivity-to-widgets-and-live-activities)

### Connectivity

HA reaches the provider over a private HTTPS link with certificate verification. The provider needs outbound access to APNs. The phone needs a separate route to HA for onboarding, registration and token upload, foreground configuration, logout, and commands. Existing update tokens can support HA-originated updates even while the phone cannot reach HA directly. A newly remote-started activity can miss its update token association during that outage. HA records that state with a bounded wait. Foreground WebSockets are for state display and close when the app leaves the foreground. [ActivityKit pushes](https://developer.apple.com/documentation/activitykit/starting-and-updating-live-activities-with-activitykit-push-notifications.md)

| Phone route | Intended behavior |
| --- | --- |
| Home Wi-Fi | Use a confirmed TLS endpoint. Optional Bonjour browses `_home-assistant._tcp` using local network permission and the declared service type. The discovery result is a suggestion, and manual URL entry is always available. Plain HTTP is reserved for an explicitly enabled, isolated development environment with fixture accounts. |
| Home Assistant Link, formerly Cloud | Use the verified HTTPS remote origin. Confirm that registration and actions work through the actual Link endpoint before offering automatic switching. |
| VPN | Use the verified TLS HA hostname over the VPN. The user can reach HA remotely without publishing its HTTP service. |
| HTTPS reverse proxy | Use a deliberately configured authenticated HA route with validated TLS, HA trusted proxies, and WebSocket forwarding. Keep the provider private and keep the phone API behind HA authentication. |

[HA instance discovery](https://contributors.home-assistant.io/core/internals/instance-discovery/), [Apple local network privacy](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy), [HA remote access](https://www.home-assistant.io/docs/configuration/remote/), [HA security guidance](https://www.home-assistant.io/docs/configuration/securing/)

## Credentials and trust boundaries

| Credential or data | Owner and handling |
| --- | --- |
| HA user password and MFA | Entered on HA's login page in an ephemeral `WKWebView`. |
| OAuth state, PKCE verifier, and authorization code | App memory for one short-lived sign-in attempt. Use system-provided randomness and hashing. Require an exact callback origin and path, consume the transaction once, validate returned state, and exchange the code on the original verified HTTPS HA origin. |
| HA refresh and access tokens | Store each endpoint's refresh token in app-only, device-bound Keychain using After First Unlock so a permitted background token sync can work after the first unlock. Keep access tokens transient and honor server expiry. Until first unlock, token upload waits. User action execution still follows the surface's authentication and unlock requirement. |
| Installation and device binding | HA generates an installation identifier and device record scoped to the authenticated user. Require authenticated ownership checks for writes. Treat HA entity IDs, device records, business keys, and ActivityKit IDs as distinct identifiers. |
| ActivityKit push tokens | App obtains them from ActivityKit and uploads them to the bound HA record over authenticated HTTPS. HA stores the active token generation by environment and scope; the provider receives only the token required for a dispatch. Redact from logs, diagnostics, and screenshots. |
| Provider service credential and APNs key | HA and the provider hold the service credential. With the managed add-on, the integration generates it and writes it to the add-on options through Supervisor. The APNs key, key ID and team settings belong in the provider. The operator pastes the key once into the integration's options flow, which relays it over loopback to the provider's authenticated key store without saving it; a key mounted by the operator still takes precedence. Use Apple provider-token authentication through a maintained library, and rotate secrets through the operator's secret store. |

[HA authentication and token revocation](https://contributors.home-assistant.io/core/internals/auth-api/), [Apple Keychain accessibility](https://developer.apple.com/documentation/security/ksecattraccessibleafterfirstunlockthisdeviceonly.md), [APNs authentication](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns)

### Browser login and endpoint profiles

Use the confirmed Home Assistant HTTPS origin for the OAuth client ID and callback, with the paths `/home_live_activities_ios` and `/home_live_activities_ios/callback`. The app opens the Home Assistant sign-in page in a nonpersistent web view, blocks navigation to other origins, and intercepts the exact callback before requesting it. PKCE S256 and one-time state bind the code to that sign-in attempt. Refresh always supplies the client ID that issued the endpoint’s token. [Home Assistant client ID rules](https://contributors.home-assistant.io/core/internals/auth-api/#your-client-id)

Use bearer authentication for targeted REST reads and HA's documented `auth_required` / `auth` WebSocket exchange for foreground updates. Restore a fresh snapshot after reconnect with bounded exponential backoff and jitter. Refresh before expiry, using a single concurrent refresh per endpoint. On a confirmed auth rejection, refresh once for replay-safe requests. A command with an ambiguous outcome goes through reconciliation even if the session also needs refresh. Route to reauthorization if HA rejects the refresh token. [HA REST API](https://contributors.home-assistant.io/core/internals/rest-api/), [HA WebSocket API](https://contributors.home-assistant.io/core/internals/websocket-api/), [HA authentication](https://contributors.home-assistant.io/core/internals/auth-api/)

### Threat model

| Threat | Control |
| --- | --- |
| Wrong HA host, malicious discovery advert, captive portal, or redirect | Treat discovery and user-entered origins as untrusted until confirmed. Require valid TLS and same-origin API requests. Block authorization forwarding across origin, redirects that leave the trusted origin, and silent scheme downgrades. For secondary URLs, require separate OAuth login. Verify that both origins can read the same short-lived, user-bound proof generated on the established installation before enrolling the second endpoint. Use distinct per-origin credentials even after verification. |
| Login CSRF or callback mix-up | One-time state and S256 PKCE, exact same-origin HTTPS callback and pinned transaction origin. Check metadata for S256 and validate endpoint origins. Exchange and revoke tokens at the origin that issued them. |
| Cross-user, cross-device, or arbitrary physical command | Require HA authentication, verify the invoking user and then the instance/device/activity binding, and resolve opaque action IDs through an HA admin-configured allowlist. Check HA permissions and live equipment state. A normal HA access token has the user's HA permissions. The app allowlist controls this integration's command endpoint. |
| Duplicate command, stale state, or uncertain transmission | Reserve a durable request ID before invocation, serialize conflicting commands per target, and check current HA state. After an ambiguous response, reconcile actual equipment state before another command. Reject expired intents and offline commands at execution time. |
| Push spam, token theft, payload disclosure, or provider exposure | Keep the provider private, authenticate its caller, apply bounded quotas and a fixed APNs topic/environment, and redact secrets. APNs and the Lock Screen receive minimal content. Activities show only what their definitions put on the Lock Screen. |
| Revoked session or retired device | Reject revoked HA sessions on command and token endpoints. Bind push registrations to the owning session where supported and validate revocation before dispatch. Verify the supported HA session-context lookup in Phase 3. Use bounded registration expiry and explicit device removal for cleanup if no supported revocation lookup exists. Treat an already accepted push as best effort and end where possible. |

[HA integration permission checks](https://contributors.home-assistant.io/security/guides/integrations/), [HA authentication](https://contributors.home-assistant.io/core/internals/auth-api/), [Apple App Intent authentication](https://developer.apple.com/documentation/appintents/intentauthenticationpolicy.md)

## Lifecycle and command contract

- Use explicit HA actions `home_live_activities.start`, `.update`, and `.end`. Admin configuration selects recipient, sources, enable flags, and action mappings. Phone registration and commands use authenticated integration endpoints with separate ownership checks. Existing Companion `notify.mobile_app_<device>` maps to a registered recipient, stable `tag` to a scoped business key, `live_update: true` to typed start/update, and `clear_notification` to end with dismissal policy. Keep existing automations available for reversible cutover. [Companion Live Activities](https://companion.home-assistant.io/docs/notifications/live-activities/)
- Version the HA request, persisted record, and APNs wire shapes independently. Use `(installation, recipient, activity key)` as the logical identity and a server-issued lifecycle ID for each start. Put an opaque lifecycle ID and activity type in immutable attributes. Store ActivityKit ID and update-token generation separately. Carry request IDs, expiry and event order in dispatch records. Keep terminal records long enough to reject bounded retries and expired updates. Publish byte-checked APNs fixtures against the Swift models in Phase 3.
- The app reconciles current activities and starts token observers when its process launches, including when iOS launches it in the background for a remote start, and asks iOS for time to finish each upload. A remote start can render before an update token is available. While awaiting the token, coalesce to the latest state and retain any pending end. Send a valid terminal state when the token arrives, or record expiry when the delivery window closes. Treat an accepted or ambiguous start as pending device evidence and suppress blind retransmission. Reconcile duplicate device activities by lifecycle ID when the app can observe them.
- Ordinary notifications use `home_live_activities.send_notification`, the phone's APNs device token, `apns-push-type: alert`, and the app bundle ID as the topic. They are not stored as Live Activities. Home Assistant remembers the buttons of each phone's last 20 notifications with buttons, so a press is accepted only from the phone's owner and only for a button that notification had. A retried press runs once. It then fires `home_live_activities_action`. Every button requires an unlocked iPhone. Administrators can rename registered phones on the dashboard and address them by that name.
- Use `apns-push-type: liveactivity`, the host app's bundle-derived topic, the matching APNs environment, and Unix-second timestamps in `aps`. Preserve event order, coalesce same-second updates, set bounded APNs expiry and meaningful `stale-date` values, and include final content state and the dismissal policy for end. Remove only the matching invalid token generation on APNs `410` and back off eligible transient responses within each request's deadline. Prefer device-local timers and restrained push frequency. Apple's native `relevance-score` orders this app's activities. Any Companion normalized score would need an explicit conversion and is outside the MVP contract. [ActivityKit push payloads and priority](https://developer.apple.com/documentation/activitykit/starting-and-updating-live-activities-with-activitykit-push-notifications.md), [APNs response classification](https://developer.apple.com/documentation/usernotifications/handling-notification-responses-from-apns), [Companion Live Activities](https://companion.home-assistant.io/docs/notifications/live-activities/)
- Report scheduled, awaiting update token, APNs accepted/rejected, observed by app, and expired as separate conditions. A provider response confirms the APNs request result. A phone observation confirms what the app could observe. Apply the same distinction between HA command acknowledgement and verified equipment state.

### Activities designed in Home Assistant

Home Assistant designs every activity; the app is a generic renderer. A definition, from the sidebar dashboard or `configuration.yaml`, lists blocks (header, text, progress, timer, rows, tiles, buttons, columns, divider) whose values are templates, Dynamic Island glances, calendars read into an `events` variable, and an action per button. Presets (entity state, waste collection, 3D print, watering) build editable definitions. New activities need no app release; only a new kind of block does, because ActivityKit renders only compiled SwiftUI. The app reports `custom_layout` (the layout version it draws) when it registers, and HA does not start an activity on a phone that cannot draw it (`not_supported_by_app`). The app ignores unknown fields and skips unknown blocks. A button press sends only the button ID; HA checks ownership and that the button is shown, runs the defined action as the phone's owner, and pushes the result. The sidebar panel and its commands require HA administrator access. See [custom-activities.md](custom-activities.md).

## Sequence diagrams

### 1. Onboarding and authorization

```mermaid
sequenceDiagram
    actor User
    participant App as iPhone app
    participant HA as Confirmed HA origin
    participant Browser as In-app sign-in page
    participant Keychain
    User->>App: Choose and confirm HTTPS origin
    App->>HA: Read authorization server metadata
    HA-->>App: S256 support and authorization endpoints
    App->>Browser: Open HA authorize URL with state and S256 challenge
    User->>Browser: Sign in and complete HA MFA
    Browser->>HA: Complete HA authorization
    Browser-->>App: Same-origin HTTPS callback with code and state
    App->>App: Verify callback, origin and one-time state
    App->>HA: Exchange code with client ID and verifier
    HA-->>App: Access and refresh tokens
    App->>Keychain: Save origin-scoped refresh token
    App->>HA: Test authenticated connection
```

### 2. Device and push-token registration

```mermaid
sequenceDiagram
    participant App as iPhone app
    participant Kit as ActivityKit
    participant HA as HA integration
    App->>Kit: Read authorization status and observe push-to-start token
    App->>HA: Register device with HA session and provisioned environment
    HA-->>App: Bound device and installation identifiers
    Kit-->>App: Current or rotated start token
    App->>HA: Upsert current token for the bound device
    HA-->>App: Registration health and token acknowledgement
```

### 3. Automatic remote start and update-token association

```mermaid
sequenceDiagram
    participant HA as HA scheduler and registry
    participant Provider
    participant APNs
    participant Kit as Device ActivityKit
    participant App as iPhone app
    HA->>HA: Reserve lifecycle and persist start dispatch
    HA->>Provider: Send typed start with registered start token
    Provider->>APNs: Submit ActivityKit start
    APNs-->>Provider: Request result
    Provider-->>HA: Classified result
    APNs-->>Kit: Deliver start when possible
    Kit-->>App: Activity and update token in available runtime
    App->>HA: Associate lifecycle, ActivityKit ID and token
    HA-->>App: Bound token acknowledgement
```

### 4. Update and end

```mermaid
sequenceDiagram
    participant Source as HA state or schedule
    participant HA as HA integration
    participant Provider
    participant APNs
    participant Kit as Device ActivityKit
    Source->>HA: Meaningful state change or terminal deadline
    HA->>HA: Apply ordered transition and coalesce updates
    alt Current update token is available
        HA->>Provider: Submit update or end with final state
        Provider->>APNs: Send ActivityKit event
        APNs-->>Provider: Request result
        Provider-->>HA: Classified result
        APNs-->>Kit: Apply event if delivered and current
    else Awaiting update token
        HA->>HA: Keep latest state or pending end until deadline
    end
```

### 5. User presses a Live Activity button

```mermaid
sequenceDiagram
    actor User
    participant iOS
    participant App as App-process intent
    participant HA as HA command endpoint
    participant State as HA state and configured script
    User->>iOS: Tap a supported control
    iOS->>User: Require authentication and unlock if locked
    iOS->>App: Run LiveActivityIntent
    App->>HA: Submit authenticated action ID and command ID
    HA->>HA: Validate ownership, allowlist, expiry and request ID
    HA->>State: Check current state and invoke eligible command
    State-->>HA: Service result and observable state
    HA-->>App: Verified outcome, failure or uncertain result
    App-->>iOS: Present feedback and reconcile activity state
```

### 6. Logout, device removal, and revocation

```mermaid
sequenceDiagram
    actor User
    participant App as iPhone app
    participant HA as HA integration and auth
    participant Provider
    User->>App: Log out and remove device
    App->>HA: Revoke device binding with current session
    HA->>HA: Disable new dispatches and cancel pending work
    opt Existing activity can still be ended
        HA->>Provider: Submit final end using current update token
    end
    HA->>HA: Purge tokens and keep bounded tombstone
    App->>HA: Revoke each origin's refresh token at its issuing origin
    App->>App: End local activities and clear credentials
    Note over User,HA: Offline logout clears the phone. Remove any remaining binding from HA administration.
```

## Vertical slices and exit gates

| Phase | Working slice and exit gate |
| --- | --- |
| 1 – Offline demo | Generate the widget target and shared Swift models, then run all three local layouts and fixtures with start/update/end on a physical iPhone. Use fixture-only intents and no HA/APNs credentials. |
| 2 – Connection | Ship one trusted HTTPS origin and MFA first, then entity discovery, reads, reconnect, logout, and independently authenticated alternate origins. Implement the minimal HA identity endpoint with the alternate-origin slice. Verify the supported HA versions and mismatched-server cases on disposable instances. |
| 3 – Remote waste | Run one HA instance, one iPhone, the private provider, and one merged waste reminder end to end. Confirm off toggle, empty/excluded days, duplicate suppression, token race, 23:00 end, and diagnostics with APNs sandbox and then TestFlight production. |
| 4 – Commands | Add persistent waste acknowledgement first, then printer pause/resume and irrigation stop/extend. Verify supported lock states, authenticated cancellation, idempotency, actual equipment state, and timeout reconciliation under supervised conditions. |
| 5 – Remote equipment | Use meaningful printer and irrigation events and prove concurrent activities, configured termination, and stale/error behavior. |
| 6 – Release and migration | Finish accessibility and privacy checks, setup and rollback documentation, signing/distribution, and an opt-in single-feature cutover before migrating other automations. |

The initial scope assumes a personal TestFlight pilot with one recipient and iOS 17.4 or newer. Confirm the test iPhone and OS, Apple Developer team access, test HA version and connectivity, and household acknowledgement semantics before the dependent live checks. Get explicit approval before deploying infrastructure, changing a live HA instance, sending a real push, or controlling equipment.

## Image paths

Optional tile images use a path in the existing version-2 content format. The app advertises layout capability 3; layout 2 remains the minimum because it can ignore the optional image and draw its symbol/title fallback. The host app prefetches same-installation `/local/` raster images through its verified HA sessions into an installation-scoped App Group cache. The rendering extension reads that cache without networking. Presentation-sized copies of the four bin images cover cold starts before the first sync. See [image paths and caching](activity-images.md). The build tracker records production App Group entitlement/profile verification and successful TestFlight uploads. Signed-device cache sharing and rendering remain open in the [acceptance plan](iphone-acceptance.md).

## Managed provider setup

The provider stays a separate process so the APNs key and its dependencies stay outside HA Core. On Home Assistant OS the integration manages it through the Supervisor client that the hassio integration provides, following the pattern Z-Wave JS uses:

- The repository root holds `repository.yaml`, so Supervisor can add it as an add-on repository and find `provider/config.yaml`. The store slug is `<sha1(repository URL)[:8]>_home_live_activities_push`.
- Nothing changes until the operator chooses **Install the push provider**. The flow then adds the repository if needed, installs the add-on, sets its options, starts it, and waits for `/v1/health` to answer with the generated credential before it saves the connection.
- An installed provider, from the store or a local `/addons` copy, is adopted with its credential, port and Apple settings, because only one provider can listen on the loopback port.
- On every load, a managed entry starts a stopped add-on and raises the `provider_unavailable` repair issue while it does not answer. **Restart provider** reapplies the integration's credential and clears the issue.
- APNs provisioning uploads the key to `POST /v1/apns-key`, which accepts only a P-256 private key and stores it in `/data/apns` with mode 0600. The flow then sets `transport: apns` and restarts. It restores the previous options if the provider does not report Apple delivery in the chosen environment.
- Without Supervisor, the setup dialog creates the entry and the options flow takes an external provider's URL and credential, as before.

The logic lives in `core/provider_setup.py` without HA imports; `provider_manager.py` adapts it to Supervisor and HA's HTTP session.
