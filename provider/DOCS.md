# Home Live Activities Push

The private APNs provider for the Home Live Activities integration. It holds the APNs
key so Home Assistant never does, and it listens only on `127.0.0.1`.

## Install on Home Assistant OS

1. Install the **Samba share** or **Advanced SSH & Web Terminal** add-on.
2. Copy this `provider` folder to `/addons/home_live_activities_push/`. It should contain
   `config.yaml`, `Dockerfile` and `hla_provider/`.
3. In **Settings → Add-ons → Add-on Store**, open the menu, choose **Check for updates**,
   and install **Home Live Activities Push** from **Local add-ons**. Supervisor builds the image on the device.
4. Set the options and start the add-on. It starts in `fixture` mode, which never contacts Apple.

## Options

| Option | Value |
| --- | --- |
| `apns_environment` | `development` for Xcode builds, `production` for TestFlight |
| `transport` | `fixture` to record requests only, `apns` to send real pushes |
| `apns_bundle_id` | The iOS app's bundle identifier |
| `apns_team_id`, `apns_key_id` | From the Apple Developer portal, needed for `apns` |
| `apns_key_file` | The `.p8` file name in `/addon_configs/<id>_home_live_activities_push/` |
| `service_token` | At least 32 random characters, also entered in the integration |
| `port` | Loopback port, 8443 by default |

The add-on refuses to start with a message naming the first invalid option. Messages
never include the token.

## Connect the integration

In **Settings → Devices & services → Home Live Activities → Configure**, set:

- Provider URL: `http://127.0.0.1:8443`
- Service credential: the same `service_token`
- APNs environment: the same `apns_environment`

## Send real pushes

Put the `.p8` key in the add-on config folder, fill in the Team ID and Key ID, set
`transport` to `apns`, and restart the add-on.
