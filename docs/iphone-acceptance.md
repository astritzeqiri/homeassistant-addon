# Signed-iPhone acceptance

This is the consolidated device acceptance plan. It is **prepared, not executed**. Simulator, browser and fixture-provider results do not close these checks. The recorded household observation on December 20 proves one remote start appeared; it does not establish the full lifecycle, interaction or accessibility matrix.

## Environment and approval

Before execution, record the installed integration version, provider version and mode, app version/build, iOS version, phone class (including Dynamic Island support), HA Core version, app/HA time zones and test date. Do not record device identifiers, private addresses, tokens or signing material. Confirm the installed dashboard contains the new readiness and delivery views and that the latest uploaded app build is actually installed.

Project `AGENTS.md` requires explicit approval before a live integration install/restart, real push, live configuration change or equipment action. Request approval for the specific installation and tests. The default pass uses a disposable activity with harmless content; it does not operate equipment. Agree its recipients and cleanup before sending. Separately approve any temporary helper or action configuration. Fixture-only preparation needs no live access.

Run one test at a time. Avoid repeated starts when an earlier start is unconfirmed: iOS can decline remote starts even after Apple accepts them. End the test and wait for its lifecycle to finish before proceeding; a two-minute test deadline is not a promise that iOS's start budget has recovered.

## Focused acceptance pass

For each row, record the provider result, the app observation and what the user actually saw separately. Record failures and uncertainty as such. Redact screenshots before retaining them. A server-closed lifecycle does not establish that the phone removed its card.

| Check | Procedure and pass condition | Result |
| --- | --- | --- |
| Delivery readiness | Open the real HA dashboard and Manage phones. Verify provider mode, environment, permission, token and layout checks match the phone. Follow the relevant recovery instruction and reopen the app to sync. | Pending |
| Background lifecycle | With the app backgrounded and screen locked, send one approved activity. Confirm its appearance, report its update token, send a meaningful update, and end it. Compare each dashboard event with the phone. | Pending |
| Closed app | Repeat one controlled start/update/end with the app normally terminated. Check force-quit separately and record the observed limitation rather than assuming delivery. | Pending |
| Live/demo content | Send the saved live preview and then the demo preview in separate completed tests. Compare titles, values, images and timers with the selected preview. Test buttons must remain inert. | Pending |
| Card and images | Check all supported block types; waste cards with 1–4 bins; bundled fallback and approved same-installation cached images. Confirm the last row/button is visible in the 160 pt Lock Screen and expanded Island card. Check compact/minimal Island glances. | Pending |
| Accessibility | Repeat a representative card in light/dark mode and large text. With VoiceOver confirm each block and button is announced once. Check long labels, missing artwork and reduced motion. Compare overflow guidance with the actual phone. | Pending |
| Navigation | Tap Lock Screen and Island activity links. Confirm Companion opens the sending home and destination. Test browser fallback only on a device where Companion is absent; do not uninstall it just for this check. | Pending |
| Permission and delayed starts | With approval, temporarily disable Live Activities, sync the app, and verify readiness explains the block. Restore the permission. An unconfirmed start must remain unconfirmed; repeated tests/Show again must not send blind duplicate starts. | Pending |
| Dismiss and restore | Dismiss a confirmed activity and sync the app. Restore once while its condition is still true. Verify one replacement, working subsequent updates and no duplicate on a repeated tap. Ensure the dashboard’s recent events describe the replacement lifecycle. | Pending |
| Harmless button action | Use a separately approved harmless HA action. Verify locked/unlocked authentication, the observed result, repeated-tap suppression and offline feedback. A service acknowledgement alone is not proof of an equipment state change. | Pending |
| Expiry and recovery | Check test expiry, stale presentation and an approved app relaunch/provider restart. Confirm pending updates/ends reconcile without a duplicate start. Do not restart the household provider without approval. | Pending |
| Ordinary notification | With notification permission enabled, send one approved harmless notification while the app is closed, observe it and verify its link. Provider acceptance alone remains insufficient. | Pending |
| Closed-app token | With the app closed, start an activity on a phone that can reach Home Assistant. Without opening the app, confirm that the dashboard reports the update token and that an update arrives. | Pending |
| Out-of-date marker | Set `stale_minutes: 15`. Confirm that a quiet activity stays current for 30 minutes, then stop the test provider and confirm that the card is marked as out of date. | Pending |
| Alerts | Make an alert's condition turn true during a run. Confirm that the phone lights up once and that the card shows the new content. | Pending |
| Restart at the limit | Use `max_hours: 0.25` with `restart_at_limit: true`. Confirm that one new card replaces the old one. | Pending |
| Fallback notification | Turn on `fallback_notification` and cause an unconfirmed start. Confirm one ordinary notification, and none after a confirmed start. | Pending |
| Rich notification | Send a time-sensitive notification with a camera picture and two harmless buttons, at home and away. Confirm the picture, the Focus behaviour, a press from the Lock Screen, and the message when Home Assistant cannot be reached. | Pending |
| Apple Watch and CarPlay | Compare the small card with the dashboard's preview for a progress, a timer and a status activity. | Pending |

## Additional release coverage

Keep these open until separately exercised: oldest supported iOS and current iOS; phone and HA in different time zones; more than one phone/home; extended lifetimes; token rotation; reinstall/revocation; connectivity loss; provider rejection and ambiguous timeouts; restore refusal after condition false, disable or completion. Prefer disposable installations and fixture transports for fault injection. Equipment-specific printer/irrigation controls require their own supervised approval and observed state checks.

## Result record

Append a dated entry to `BUILD_TRACKER.md` with the environment, approved scope, each observed outcome and remaining failures. Update the Result column only after observation. Restore temporary permissions/configuration and end/remove test activities as agreed. Keep old build uploads and individual successes as historical evidence; they do not automatically satisfy this matrix.
