# Home Assistant onboarding

## Configure a signed iPhone build

1. Use Home Assistant Core 2026.10 or later with a working HTTPS URL. Home Assistant Link, an HTTPS reverse proxy, or a reachable TLS hostname over home Wi-Fi or VPN can supply that address. The address must be the final server origin, including its nonstandard port if applicable. Optional Bonjour search lists the HTTPS addresses Home Assistant advertises and requires Local Network access. [HA authentication](https://contributors.home-assistant.io/core/internals/auth-api/), [HA discovery](https://contributors.home-assistant.io/core/internals/instance-discovery/), [HA remote access](https://www.home-assistant.io/docs/configuration/remote/)
2. Build the `HomeAssistantAddon` scheme. The team and push entitlement are configured in [project.yml](../project.yml).
3. Open **Servers → Add server** on the iPhone. Enter or discover the address, select its role, and confirm the exact origin. Complete sign-in on Home Assistant’s page and enter MFA if enabled. The app derives its OAuth client ID and callback from the selected HTTPS address. A successful connection lists the Core version and time zone. **Test connection** rechecks the verified route. [Home Assistant authentication](https://contributors.home-assistant.io/core/internals/auth-api/#your-client-id)

If you signed in with an earlier development build that used a hosted callback, sign in again from the saved server. Its mappings and device registration stay in place.

Home Assistant can return full URLs or the paths `/auth/authorize` and `/auth/token` in its OAuth discovery response. The app uses the confirmed HTTPS server for both. If the response gives full URLs for a different host, check **Settings → System → Network** and your reverse proxy against the address you entered. [Home Assistant OAuth discovery troubleshooting](https://www.home-assistant.io/integrations/mcp_server/#symptom-oauth-discovery-fails-or-authorization-server-metadata-is-rejected)

When running in Simulator, use Xcode's normal ad hoc signing for the app. A completely unsigned simulator build can compile and exercise injected fixtures, but the live app requires signing for Keychain access.

## Add a second address

Follow the [integration installation guide](../README.md#install-the-home-assistant-integration) on an approved test instance. The first address works with stock HA Core. The integration provides second-address verification and the remote Live Activity registry described in [Remote waste Live Activity](remote-live-activities.md). Pushes stay off until its provider options are set. It can be removed through **Devices & services**, followed by removing its directory and restarting when uninstalling the code. [HA integration architecture](https://contributors.home-assistant.io/core/integrations/concepts/), [HA config entries](https://contributors.home-assistant.io/core/integrations/config-entries/)

From the server details, choose the second address and sign in independently as the same HA user while both addresses are reachable. The app creates a short-lived proof using the established address and consumes it on the candidate address. The candidate receives only the proof ID and its own OAuth token. Selecting **Preferred address** changes which verified origin is tried first. Automatic fallback on connection failure uses the other origin's own saved session. Disconnected or revoked endpoints can be signed into again from the server details.

## Create a TestFlight build

Use the **HomeAssistant Live Activities** App Store Connect record for bundle ID `com.astritzeqiri.homeassistantaddon` and an internal tester group under **TestFlight**.

1. Increment `CURRENT_PROJECT_VERSION` in `project.yml` and run `xcodegen generate`. The app and widget take their version and build number from it. App Store Connect rejects a build number it has already received.
2. In Xcode, select the **HomeAssistantAddon** scheme and **Any iOS Device**, then **Product → Archive**. In Organizer, choose **Distribute App → TestFlight Internal Only**. To use the command line instead, archive and export with [the export options](../Config/ExportOptions.plist), then upload the `.ipa` with Transporter:

   ```sh
   xcodebuild -project HomeAssistantAddon.xcodeproj -scheme HomeAssistantAddon -configuration Release \
     -destination 'generic/platform=iOS' -archivePath build/HomeAssistantAddon.xcarchive -allowProvisioningUpdates archive
   xcodebuild -exportArchive -archivePath build/HomeAssistantAddon.xcarchive -exportPath build/export \
     -exportOptionsPlist Config/ExportOptions.plist -allowProvisioningUpdates
   ```

3. Once Apple processes the build, add it to the internal tester group. The app declares `ITSAppUsesNonExemptEncryption = NO` because it uses only standard HTTPS/TLS, so no export-compliance question appears. TestFlight builds use the production APNs environment, so the provider needs the production setting for them.

## Configure sources and sign out

Open **Entity and waste mappings** to choose calendars by waste type or a pickup sensor. The sensor defaults to the `pickups` attribute and the keys `bio`, `residual`, `paper`, and `packaging`; these can be adjusted. **Check upcoming collections** reads the sensor or queries 31 calendar days through `calendar.get_events`, interpreted in HA's time zone. Printer and irrigation selections include state, timing, and optional script references. Script references are saved for a later phase; this screen reads HA state and calendar data. [Calendar action](https://www.home-assistant.io/actions/calendar.get_events/), [REST response data](https://contributors.home-assistant.io/core/internals/rest-api/), [WebSocket subscriptions](https://contributors.home-assistant.io/core/internals/websocket-api/#subscribe-to-entities)

Use **Sign out** to remove the server profile and request refresh-token revocation at each issuing origin. If revocation cannot be confirmed, revoke the remaining session in your HA user profile. Credentials are held in app-only, device-bound Keychain storage. The optional QR shortcut is deferred. [HA token revocation](https://contributors.home-assistant.io/core/internals/auth-api/#revoke-a-token)

## Acceptance checks

- Use the `HomeAssistantAddon` scheme to run the iOS fixture tests without credentials. Use `python3 -m unittest discover -s Tests/homeassistant` for the standalone tests. The [Core smoke test](../Tests/homeassistant/run_core_smoke.py) includes the command to run it in an isolated Home Assistant container with the repository mounted read-only and networking limited to loopback.
- On a signed iPhone connected to an approved test instance, verify one stock HA login with MFA, cancellation, a rejected or expired callback, and reauthorization after revocation.
- Verify two addresses for the same test installation. Try a different HA test instance and a different user, then confirm both are rejected for the second address. Disconnect the preferred route and confirm fallback in the connection status.
- Change a mapped test entity, background the app, and open the server again. Verify a fresh initial snapshot, later deltas, and clear connection status when unavailable.
- Check a calendar with timed and all-day events and a sensor with the equivalent data. Check both an ordinary HA user and an admin. Confirm that logout removes the local profile and revokes each reachable session.
