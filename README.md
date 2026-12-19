# Home Live Activities

Show Home Assistant updates on your iPhone Lock Screen and Dynamic Island. The iPhone app includes an offline demo, a scheduled waste reminder, and a layout for custom activities defined in Home Assistant.

## Install the Home Assistant integration

Use an administrator account on Home Assistant Core **2026.10 or later**. The integration has been tested on **Core 2026.11.0**.

### Copy the files and restart Home Assistant

1. [Download the repository ZIP](https://github.com/astritzeqiri/homeassistant-addon/archive/refs/heads/main.zip) and extract it, or clone it with Git.
2. Copy the entire [`homeassistant/custom_components/home_live_activities/`](homeassistant/custom_components/home_live_activities) folder into `custom_components/` next to your Home Assistant `configuration.yaml`. Create `custom_components/` if needed. On Home Assistant OS, the final path is `/config/custom_components/home_live_activities/manifest.json`.
3. Go to **Settings → System**, select the power icon, then choose **Restart Home Assistant**.

### Add Home Live Activities

After Home Assistant restarts, open **Settings → Devices & services → Add integration**, search for **Home Live Activities**, and add it.

If you see **“This integration does not support configuration via the UI”** or the search returns no match, check that the full folder is at the path above and restart Home Assistant normally. If the error persists, open **Settings → System → Logs** and search for `home_live_activities` to see why it failed to load.

Remote delivery stays off until you configure the push provider.

## Install the push provider

On **Home Assistant OS**, copy [`provider/`](provider) to `/addons/home_live_activities_push/`. Refresh the add-on store, then install **Home Live Activities Push** from **Local add-ons**. Set a service credential of at least 32 random characters and start the add-on in its default `fixture` mode. This mode records requests for testing and keeps them local. [Add-on installation and options](provider/DOCS.md)

In **Settings → Devices & services → Home Live Activities → Configure**, set the provider URL to `http://127.0.0.1:8443`, use the same service credential, and match the provider's APNs environment. For other Home Assistant installations, run the provider as a standalone container. [Standalone provider and APNs setup](docs/remote-live-activities.md#set-up-a-test-installation)

## Connect the iPhone app

1. Build the **HomeAssistantAddon** scheme in Xcode for an iPhone on **iOS 17.4 or later**. Connecting the app requires a reachable HTTPS Home Assistant URL and the OAuth client and callback settings. [Signing and onboarding](docs/home-assistant-onboarding.md#configure-a-signed-iphone-build)
2. In the app, open **Servers → Add server**, sign in, then select **Register this iPhone** from the server details.
3. For waste reminders, save your calendar or sensor mapping and select **Use this iPhone for waste reminders** as an administrator. For other activities, add a definition under `home_live_activities.activities` in `configuration.yaml` and run the integration's **Reload activities** action. [Custom activity examples](docs/custom-activities.md)

To deliver activities to an iPhone, configure the provider with an APNs key and switch it to `apns` mode. Use `development` for Debug builds and `production` for TestFlight. The [build tracker](BUILD_TRACKER.md) records the current verification status.

## Update or uninstall

To update, replace the integration directory with the new copy and restart Home Assistant. To uninstall, remove any registered phones, delete the **Home Live Activities** entry from **Devices & services**, delete the integration directory, and restart Home Assistant. Remove the provider add-on separately if you installed it.
