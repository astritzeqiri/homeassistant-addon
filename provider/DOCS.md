# Home Live Activities Push

The private APNs provider for the Home Live Activities integration. It holds the APNs
key so Home Assistant never does, and it listens only on `127.0.0.1`. It delivers Live
Activity pushes and ordinary alert notifications. Version 0.4.0 is required for notifications, and 0.5.0 for alerts on updates, time-sensitive delivery, notification pictures and notification buttons.

## Install on Home Assistant OS

Let the integration install it: choose **Install the push provider** when you add
**Home Live Activities**, or later from **Settings → Devices & services → Home Live
Activities → Configure**. The integration then:

1. adds `https://github.com/astritzeqiri/homeassistant-addon` as an add-on repository;
2. installs this add-on, which Supervisor builds on the device;
3. creates a random service credential and saves it in the add-on options and the integration;
4. starts the add-on in `fixture` mode and checks `/v1/health` with that credential.

If the add-on is already installed, including a local copy in `/addons`, setup reuses it
and keeps its credential, port and Apple settings rather than installing a second provider.
When it stops answering, the integration starts it again on load and raises a repair issue
if that fails. **Configure → Restart provider** reapplies the integration's credential and restarts it.

## Add the APNs key

Choose **Configure → Add or replace the APNs key**, then enter the Team ID, the Key ID and
the APNs environment, and paste the `.p8` file. The integration sends the key to this add-on
over loopback, authenticated with the service credential. The add-on stores it in its private
data folder (`/data/apns`, mode 0600). Neither Home Assistant nor the add-on options keep the key.
The integration then sets `transport` to `apns` and restarts the add-on. If the add-on does not
come back with Apple delivery, the previous options are restored.

A key placed by hand in `/addon_configs/<id>_home_live_activities_push/` under the
`apns_key_file` name still takes precedence over an uploaded key.

## Options

The integration sets these. You can still change them under the add-on's **Configuration** tab.

| Option | Value |
| --- | --- |
| `apns_environment` | `development` for Xcode builds, `production` for TestFlight |
| `transport` | `fixture` to record requests only, `apns` to send real pushes |
| `apns_bundle_id` | The iOS app's bundle identifier |
| `apns_team_id`, `apns_key_id` | From the Apple Developer portal, needed for `apns` |
| `apns_key_file` | A `.p8` file name in the add-on config folder, used instead of an uploaded key |
| `service_token` | At least 32 random characters, shared with the integration |
| `port` | Loopback port, 8443 by default |

The add-on refuses to start with a message naming the first invalid option. Messages
never include the token or the key. After you change `service_token` by hand, choose
**Restart provider** in the integration so both sides use the same value.

## Without Supervisor

On Home Assistant Container or Core, run the same image as a standalone container with the
environment in `provider.env.example`, then use **Configure → Use an external provider** in the
integration.
