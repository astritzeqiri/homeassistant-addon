<p align="center">
  <img src="custom_components/home_live_activities/brand/icon.png" alt="Home Live Activities logo" width="112" />
</p>

<h1 align="center">Home Live Activities</h1>

<p align="center">
  Your home, at a glance. On your iPhone Lock Screen and Dynamic Island.
</p>

<p align="center">
  <a href="https://github.com/astritzeqiri/homeassistant-addon/releases/latest"><img src="https://img.shields.io/github/v/release/astritzeqiri/homeassistant-addon?style=flat-square" alt="Latest integration release" /></a>
  <a href="#install-the-home-assistant-integration"><img src="https://img.shields.io/badge/Marketplace-Custom%20repository-41BDF5?style=flat-square" alt="Home Assistant Marketplace custom repository" /></a>
  <a href="#home-assistant-202610"><img src="https://img.shields.io/badge/HACS-Custom%20integration-41BDF5?style=flat-square" alt="HACS custom integration" /></a>
  <a href="docs/compatibility.md"><img src="https://img.shields.io/badge/iOS-17.4%2B-77EBD3?style=flat-square" alt="iOS 17.4 or later" /></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#what-you-need">Requirements</a> ·
  <a href="#install-the-home-assistant-integration">Installation</a> ·
  <a href="#documentation">Documentation</a>
</p>

Keep an eye on the washing machine, tomorrow’s bins, a 3D print or garden watering without opening Home Assistant. Design activities in the **Live Activities** sidebar, choose when they appear, and add buttons that run your Home Assistant actions.

**Home Assistant designs the activity. The native SwiftUI app brings it to your iPhone.** New activities use the same layout blocks, so they need no app update.

> [!IMPORTANT]
> This project includes a Home Assistant integration, a separate push provider and an iPhone app. Real delivery needs an **Apple APNs key from the developer team that signs the app**. Without it, the provider runs in test mode and nothing reaches your phone. Build and sign the app in Xcode, or use a TestFlight build shared with you.

## Features

- **Lock Screen and Dynamic Island** — native Live Activities with progress, countdowns, status and compact glances.
- **A visual activity editor** — combine headers, text, progress, timers, detail rows, tiles, images, buttons, columns and dividers, with a live preview.
- **Starting points you can make your own** — entity state, waste collection, 3D printing and watering presets, or a blank activity.
- **Home Assistant decides when** — use entity states, templates and calendars to start, update and end activities. YAML definitions work alongside the visual editor.
- **Buttons connected to your home** — map selected buttons to Home Assistant actions, with ownership checks and duplicate suppression.
- **Alerts when it matters** — updates stay silent, and the changes you choose light up the phone.
- **Apple Watch and CarPlay** — a small card made from the same activity, on iOS 18 and later.
- **Entities for automations** — whether each activity is running, each phone is ready and the push provider answers.
- **Rich notifications** — time-sensitive, with pictures and buttons.
- **Automation-friendly notifications** — each registered phone gets a `notify.live_activities_<phone>` action. Supported Companion app Live Activity fields work with a changed action name; [see examples](docs/custom-activities.md#live-activities-from-an-action).
- **A provider you host** — on Home Assistant OS, the integration manages the push add-on through Supervisor. Container and Core installations can use an external provider.
- **Try it first** — an offline iPhone demo, dashboard previews and an explicit provider test mode help you explore before configuring Apple delivery.

## Screenshots

Desktop captures of the actual integration running in a local **Home Assistant Core 2026.11.0** test instance. All activity content and the registered phone are mock data. The provider uses fixture transport; these screenshots do not demonstrate delivery to an iPhone.

### Design an activity

![Desktop Home Assistant activity editor with a sample washing machine activity and live preview](docs/images/activity-editor.png)

### Make it your own

![Desktop Home Assistant editor with a sample waste collection activity, colour swatches and the bin pictures in the preview](docs/images/waste-collection.png)

### Arrange it visually

![Desktop Home Assistant visual designer with the waste collection layout, bin artwork choices and colour picker](docs/images/visual-designer.png)

### Manage your phones

![Desktop Home Assistant integration showing a mock registered iPhone and provider test mode](docs/images/manage-phones.png)

## What you need

- Home Assistant Core **2026.10 or later**, with an administrator account and an HTTPS address the iPhone can reach.
- The **Home Live Activities iPhone app** on iOS 17.4 or later.
- An **APNs key (.p8) from the Apple Developer team that signs that app** (bundle ID `com.astritzeqiri.homeassistantaddon`). Apple delivers pushes only with a key from that team. Without the key, the push provider runs in test mode: it records pushes and nothing reaches a phone, so you can design activities and preview them, but not see them on the iPhone.

## Install the Home Assistant integration

Use an administrator account on Home Assistant Core **2026.10 or later**. The integration has been tested on **Core 2026.11.0**.

<!-- ha-marketplace:exclude-start -->

### Home Assistant 2026.11 and later

[![Open Home Live Activities in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=astritzeqiri&repository=homeassistant-addon&category=integration)

1. Open the button above, or go to **Settings → Marketplace → Add from link** and enter `https://github.com/astritzeqiri/homeassistant-addon`.
2. Connect GitHub if prompted. If you started from the button, open it again after connecting. Select **Add**, choosing **Integration** if the Marketplace asks for a type.
3. Open **Home Live Activities**, select **Install**, then confirm the version. Restart Home Assistant if prompted. [Home Assistant Marketplace guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)

### Home Assistant 2026.10

[![Open Home Live Activities in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=astritzeqiri&repository=homeassistant-addon&category=integration)

In HACS, open **⋮ → Custom repositories**, add `https://github.com/astritzeqiri/homeassistant-addon` as an **Integration**, then download **Home Live Activities** and restart Home Assistant. [HACS custom repository guide](https://www.hacs.dev/docs/faq/custom_repositories/)

<details>
<summary>Install manually</summary>

Download and extract the [repository ZIP](https://github.com/astritzeqiri/homeassistant-addon/archive/refs/heads/main.zip). Copy [`custom_components/home_live_activities/`](custom_components/home_live_activities/) into the `custom_components/` directory next to `configuration.yaml`, then restart Home Assistant.

</details>

<!-- ha-marketplace:exclude-end -->

### Add Home Live Activities

[![Add Home Live Activities to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=home_live_activities)

Complete the setup dialog when it opens, or go to **Settings → Devices & services → Add integration** and search for **Home Live Activities**. If setup is unavailable after installation and restart, look for `home_live_activities` in **Settings → System → Logs**.

Remote delivery stays off until you configure the push provider.

## Install the push provider

On **Home Assistant OS**, choose **Install the push provider** in the setup dialog, or later from **Settings → Devices & services → Home Live Activities → Configure**. Supervisor adds this repository as an add-on repository, then builds, configures and starts **Home Live Activities Push** on the device. The integration creates the service credential and checks that the provider answers. No Samba, SSH or copied credentials are needed. The provider starts in test mode (`fixture`), which records requests and never contacts Apple. The **Live Activities** panel shows this as **Test mode** until you add the APNs key. If you already installed the provider as a local add-on, setup reuses it and its credential. [Add-on details](provider/DOCS.md)

Without Supervisor (Home Assistant Container or Core), run the provider as a standalone container, then enter its URL, service credential and APNs environment under **Configure → Use an external provider**. [Standalone provider and APNs setup](docs/remote-live-activities.md#set-up-a-test-installation)

## Connect the iPhone app

1. Build the **HomeAssistantAddon** scheme in Xcode for an iPhone on **iOS 17.4 or later**. Connecting the app requires a reachable HTTPS Home Assistant URL. [Signing and onboarding](docs/home-assistant-onboarding.md#configure-a-signed-iphone-build)
2. In the app, open **Servers → Add server**, and sign in. The app registers this iPhone and then asks to allow notifications. If registration fails, the server details say why and offer **Register this iPhone**.
3. Open **Live Activities** in the Home Assistant sidebar as an administrator, then choose **New activity** and a starting point such as an entity state, waste collection, 3D print or watering. Lay out the blocks and buttons, choose the phones, and check the live preview. After saving, **Show on my phone** puts the activity on its phones for two minutes, whatever its condition says. The same panel lists registered phones so you can rename them. Scripts can send ordinary notifications with `home_live_activities.send_notification`. [Dashboard and YAML examples](docs/custom-activities.md)

To deliver activities to an iPhone, open **Configure → Add or replace the APNs key** and upload the `.p8` key with its Team ID and Key ID once. The dialog links to the Keys page of the Apple Developer account where the key is created. The integration hands the key to the provider and does not keep it, then switches the provider to Apple delivery. Use `development` for Debug builds and `production` for TestFlight. The [build tracker](BUILD_TRACKER.md) records the current verification status.

## Update or uninstall

Install updates through **Settings → Updates** for Marketplace installs, or through HACS for HACS installs. For a manual install, replace the integration directory and restart Home Assistant.

To uninstall, remove any registered phones, delete the **Home Live Activities** entry from **Devices & services**, then uninstall the package from the Marketplace or HACS and restart if prompted. For a manual install, remove the integration directory and restart Home Assistant. Uninstall the **Home Live Activities Push** add-on separately from **Settings → Add-ons**.

## Documentation

| Guide | What you’ll find |
| --- | --- |
| [Designing activities](docs/custom-activities.md) | Visual editor, presets, templates, buttons, YAML and notification examples |
| [iPhone setup](docs/home-assistant-onboarding.md) | Xcode signing, Home Assistant sign-in and phone registration |
| [Push provider add-on](provider/DOCS.md) | Managed installation on Home Assistant OS and provider options |
| [Remote delivery](docs/remote-live-activities.md) | External provider setup, APNs environments and fixture testing |
| [Activity images](docs/activity-images.md) | Supported image paths, caching and fallbacks |
| [Compatibility](docs/compatibility.md) | Supported versions, platform limits and device checks |
| [Architecture](docs/architecture.md) | Component responsibilities, authentication and lifecycle decisions |
| [Build tracker](BUILD_TRACKER.md) | Releases, verification results and remaining acceptance checks |

## Development status

The app, integration and provider have automated fixture, simulator and disposable Home Assistant checks. Verification varies by feature: real Supervisor installation, signed-device interaction and end-to-end delivery checks remain open where noted in the [build tracker](BUILD_TRACKER.md).

Found a problem or have an idea? [Open an issue](https://github.com/astritzeqiri/homeassistant-addon/issues). Include the integration version, iOS version and relevant redacted diagnostics.
