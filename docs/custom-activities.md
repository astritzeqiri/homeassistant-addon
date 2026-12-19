# Activities defined in Home Assistant

The waste, printer and irrigation activities have their own designs in the app. Define custom activities in the Home Assistant dashboard or in `configuration.yaml`. The app draws them from a fixed set of blocks, so adding a definition needs no app release.

## Dashboard

Sign in to Home Assistant as an administrator and open **Live Activities** in the sidebar. The integration adds this panel when it loads. [Home Assistant custom panels](https://contributors.home-assistant.io/frontend/custom-ui/panel/)

1. Choose **New activity** and enter a name. The editor suggests an activity ID.
2. Select an entity and the state that should keep the activity running. Use **Template or fixed value** for a more complex condition.
3. Choose all compatible phones or select individual registered phones. The dashboard shows phone registration and provider configuration. Provider settings are available through **Integration settings**. Waste mapping is available in the iPhone app.
4. Enter the title, status, and other content you want on the phone. Select an `@entity` suggestion to use its state directly, or enter a Home Assistant template to format a value or read an attribute. Choose the layout, accent, progress, timer, and detail rows as needed.
5. Select **Render preview** to inspect the content with current entity values. The preview is an approximation of the iPhone layout and sends no push. New definitions start disabled. Enabling and saving one whose condition already matches can start delivery immediately.

The dashboard saves edits immediately in Home Assistant storage and applies them without a restart. Disable an activity to end its current run, or delete it to remove the definition and end the run. Use **Refresh dashboard** to update delivery status. Existing YAML activities can be viewed and previewed here. Edit those in `configuration.yaml` and use **Reload activities**. Give each activity an ID unique across both sources.

## Example

```yaml
home_live_activities:
  activities:
    - id: washer
      name: Washing machine
      active: "{{ is_state('sensor.washer_state', 'running') }}"
      title: Washing machine
      subtitle: "{{ state_attr('sensor.washer_state', 'program') }}"
      style: progress
      progress: "{{ states('sensor.washer_progress') }}"
      timer_end: "{{ states('sensor.washer_end_time') }}"
      symbol: washer.fill
      accent: teal
      status: "{{ 'Spinning' if is_state('sensor.washer_phase', 'spin') else 'Washing' }}"
      rows:
        - label: Spin
          value: "{{ states('sensor.washer_spin') }} rpm"
      dismissal: default

    - id: away
      name: Away mode
      devices: ["<device_id from list_activities>"]
      active: "{{ is_state('input_boolean.away', 'on') }}"
      title: Away mode
      style: list
      symbol: house.fill
      accent: indigo
      compact: "{{ states.binary_sensor | selectattr('state', 'eq', 'on') | list | count }} open"
      rows:
        - {symbol: lock.fill, label: Front door, value: "{{ states('lock.front_door') | title }}"}
        - {symbol: door.garage.closed, label: Garage, value: "{{ states('cover.garage') | title }}"}
```

After editing, call **Home Live Activities: Reload activities** (`home_live_activities.reload`). **List activities** (`home_live_activities.list_activities`) shows each activity's state, what it sent to each phone, and the registered phones with their device IDs. Both are admin actions.

## Test a print with the app in the background

In an approved Home Assistant test instance, add this entry under `home_live_activities.activities`. Substitute the printer's status and progress entity IDs and its actual printing state. Set `devices` to the TestFlight iPhone's registered device ID.

```yaml
- id: test_print
  name: 3D print
  devices: ["<TestFlight iPhone device ID>"]
  active: "{{ is_state('sensor.printer_status', 'printing') }}"
  title: 3D print
  style: progress
  progress: "{{ states('sensor.printer_progress') }}"
  status: "{{ states('sensor.printer_status') | title }}"
```

Configure the provider for production APNs, then sign in once on the TestFlight iPhone and confirm registration in the server's Live Activities section. Return to the Home Screen, lock the iPhone, and use an approved test print or test entities to trigger the transition into `printing`. Check that the activity appears, updates as progress changes, and ends when the printer leaves `printing`. Repeat separately after swiping the app away from the app switcher. Record what the phone displays and the provider result. [Remote delivery setup](remote-live-activities.md)

## Fields

Every text field can be a Home Assistant template. Templates are rendered again whenever an entity they read changes.

| Field | Default | Meaning |
| --- | --- | --- |
| `id` | required | Lowercase identifier, up to 32 characters. Part of each activity key. |
| `name` | `id` | Shown in the app's server screen and used as the title when `title` renders empty. |
| `enabled` | `true` | `false` ends a running activity and starts nothing. |
| `devices` | `all` | `all` means every registered phone whose app can draw custom activities. Or a list of device IDs from `list_activities`. |
| `active` | required | While it renders true (`true`, `on`, `yes`, a non-zero number), the activity runs. |
| `title` | required | Up to 40 characters. |
| `subtitle`, `status` | none | Up to 80 and 24 characters. `status` is the colored text at the top right. |
| `style` | `standard` | `standard`, `progress`, `timer` or `list`. It picks the leading block. |
| `progress` | none | A percentage from 0 to 100. |
| `timer_end`, `timer_start` | none | ISO time, a Unix timestamp, or a local time without offset. The timer ticks on the phone, so no pushes are needed. |
| `counts_down` | `true` | `false` counts up from `timer_start`, or from `timer_end` when there is no start. |
| `rows` | none | Up to 4 rows of `label`, `value` and an optional `symbol`, each up to 32 characters. |
| `compact` | none | Up to 10 characters for the Dynamic Island. Otherwise it shows progress, then the timer, then the symbol. |
| `symbol` | house | Any [SF Symbol](https://developer.apple.com/sf-symbols/) name available on the phone. |
| `accent` | `blue` | `blue`, `teal`, `green`, `yellow`, `orange`, `red`, `pink`, `purple`, `indigo` or `gray`. |
| `max_hours` | `8` | 0.25 to 8. Apple ends Live Activities after eight hours. |
| `min_update_seconds` | `30` | 10 to 3600. Changes inside this interval are held and sent together when it passes. |
| `dismissal` | `immediate` | `default` leaves the final state on the Lock Screen for up to four hours. |

## How it behaves

- **Runs.** Each period in which `active` is true is one run, with the key `custom:<id>:<UTC start>`. When `active` turns false, the activity ends with the content rendered at that moment, so a final "Done" state can stay on screen. The next run starts a new activity.
- **Ended early.** An activity dismissed on the phone, or one that reached `max_hours`, stays ended until the next run.
- **Bad values.** A template that fails or renders `unknown`, `unavailable` or an invalid value drops only its block. A style whose block is missing falls back to `standard`. `list_activities` reports these as `warnings`. An `active` template that cannot be rendered leaves a running activity as it is and starts nothing.
- **Startup.** Templates are tracked only once Home Assistant has started, so entities that are still unavailable during startup cannot end a running activity. Each run is stored, so a restart continues the same activity.
- **Pushes.** Unchanged content sends nothing. A timer end that moves by less than 30 seconds is not a change. Starts and ends are sent at once. Updates are spaced by `min_update_seconds` and use APNs priority 5.
- **Invalid configuration.** A reload with an error changes nothing: the loaded activities keep running, and the action names the activity and field to fix.
- **Older apps.** The app reports what it can draw when it registers. A phone with an older build is left out of `all`. Listed by ID, it shows `not_supported_by_app` until the app is updated, and the activity starts then.

## What needs an app release

The blocks are drawn by code compiled into the widget extension, and Apple does not let it load new UI or code. These need an app update:

- a new kind of block, such as a chart, or a new style;
- custom images (the app has SF Symbols only, and Live Activities cannot load network images);
- buttons on the activity. They come with the Phase 4 controls.

A new block raises `CustomActivity.layoutVersion`, which the app reports as `custom_layout`. The app ignores fields and falls back on styles and accents that it does not know, so a newer integration does not break an older app.

## Tests

- `python3 -m unittest discover -s Tests/homeassistant` includes [`test_custom_activities.py`](../Tests/homeassistant/test_custom_activities.py), which covers definitions, rendering fallbacks, throttling, runs, and older apps.
- [`run_custom_smoke.py`](../Tests/homeassistant/run_custom_smoke.py) runs a YAML-defined activity through HA Core, the integration and the fixture provider in a network-disabled container. Its docstring has the command.
- The iOS tests decode the published [`examples/apns/custom-*.json`](../examples/apns) payloads and check the fallbacks.
