# Home Live Activities

Show Home Assistant updates on your iPhone Lock Screen and Dynamic Island. The iPhone app includes an offline demo, a scheduled waste reminder, and a layout for custom activities defined in Home Assistant.

## Install the Home Assistant integration

Use an administrator account on Home Assistant Core **2026.10 or later**. The integration has been tested on **Core 2026.11.0**.

### Home Assistant 2026.11 and later

[![Open Home Live Activities in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=astritzeqiri&repository=homeassistant-addon&category=integration)

1. Open the button above, or go to **Settings → Marketplace → Add from link** and enter `https://github.com/astritzeqiri/homeassistant-addon`.
2. Connect GitHub if prompted. If you started from the button, open it again after connecting. Choose **Integration** if the Marketplace asks for a type.
3. Open **Home Live Activities**, select **Install**, then confirm the version. Restart Home Assistant if prompted. [Home Assistant Marketplace guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)

### Home Assistant 2026.10

In [HACS](https://www.hacs.xyz/docs/use/), open **⋮ → Custom repositories**, add `https://github.com/astritzeqiri/homeassistant-addon` as an **Integration**, then download **Home Live Activities** and restart Home Assistant.

<details>
<summary>Install manually</summary>

Download and extract the [repository ZIP](https://github.com/astritzeqiri/homeassistant-addon/archive/refs/heads/main.zip). Copy [`custom_components/home_live_activities/`](custom_components/home_live_activities/) into the `custom_components/` directory next to `configuration.yaml`, then restart Home Assistant.

</details>

### Add Home Live Activities

Complete the setup dialog when it opens, or go to **Settings → Devices & services → Add integration** and search for **Home Live Activities**. If setup is unavailable after installation and restart, look for `home_live_activities` in **Settings → System → Logs**.

Remote delivery stays off until you configure the push provider.

## Install the push provider

On **Home Assistant OS**, copy [`provider/`](provider) to `/addons/home_live_activities_push/`. Refresh the add-on store, then install **Home Live Activities Push** from **Local add-ons**. Set a service credential of at least 32 random characters and start the add-on in its default `fixture` mode. This mode records requests for testing and keeps them local. [Add-on installation and options](provider/DOCS.md)

In **Settings → Devices & services → Home Live Activities → Configure**, set the provider URL to `http://127.0.0.1:8443`, use the same service credential, and match the provider's APNs environment. For other Home Assistant installations, run the provider as a standalone container. [Standalone provider and APNs setup](docs/remote-live-activities.md#set-up-a-test-installation)

## Connect the iPhone app

1. Build the **HomeAssistantAddon** scheme in Xcode for an iPhone on **iOS 17.4 or later**. Connecting the app requires a reachable HTTPS Home Assistant URL and the OAuth client and callback settings. [Signing and onboarding](docs/home-assistant-onboarding.md#configure-a-signed-iphone-build)
2. In the app, open **Servers → Add server**, sign in, then select **Register this iPhone** from the server details.
3. For waste reminders, save your calendar or sensor mapping and select **Use this iPhone for waste reminders** as an administrator. For custom activities, open **Live Activities** in the Home Assistant sidebar as an administrator, then choose **New activity**. Set the trigger and recipients, compose the iPhone content, and render a preview before enabling it. [Dashboard and YAML examples](docs/custom-activities.md)

To deliver activities to an iPhone, configure the provider with an APNs key and switch it to `apns` mode. Use `development` for Debug builds and `production` for TestFlight. The [build tracker](BUILD_TRACKER.md) records the current verification status.

## Update or uninstall

Install updates through **Settings → Updates** for Marketplace installs, or through HACS for HACS installs. For a manual install, replace the integration directory and restart Home Assistant.

To uninstall, remove any registered phones, delete the **Home Live Activities** entry from **Devices & services**, then uninstall the package from the Marketplace or HACS and restart if prompted. For a manual install, remove the integration directory and restart Home Assistant. Remove the provider add-on separately if you installed it.
