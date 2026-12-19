# Designing activities in Home Assistant

Every Live Activity is designed in Home Assistant. The iPhone app knows nothing about washers, bins or printers: it draws a list of blocks (a header, progress, a timer, rows, tiles, buttons and a few more) and sends button presses back. A new activity, or a change to one, needs no app release.

Tiles can carry [image paths](activity-images.md), including the waste dashboard’s bin artwork. Layout-3 apps display cached images; earlier layout-2 apps retain the symbol and title fallback.

Design activities in the **Live Activities** dashboard or in `configuration.yaml`. Both use the same format.

## Dashboard

If you accidentally swipe away a Live Activity, open the iOS app, open its connected Home Assistant server, and select **Show again** next to the activity under **Remote Live Activities**. **Refresh activities** reloads the list. This needs the app and integration versions that support restoration, a reachable server, Live Activities permission, and a working push provider. Ordinary notification history is not restored.

Restoration applies only to this phone. Home Assistant checks that the definition is enabled, still targets it, has a currently true condition and has not been ended by an activity button. It uses freshly rendered content, keeps the original expiry time and run variables, and creates a new lifecycle so late reports from the dismissed one cannot close its replacement. Automatic template updates continue to respect dismissal until you explicitly restore. The app checks whether the activity is already present before requesting a replacement; a start still in transit can remain uncertain, and device delivery needs signed-iPhone verification. [ActivityKit lifecycle](https://developer.apple.com/documentation/activitykit/displaying-live-data-with-live-activities)

Sign in to Home Assistant as an administrator and open **Live Activities** in the sidebar. The integration adds this panel when it loads. [Home Assistant custom panels](https://contributors.home-assistant.io/frontend/custom-ui/panel/)

1. Choose **New activity** and pick a starting point: a blank activity, an entity state (such as a washer that is running), a waste collection from calendars, a 3D print or watering. Fill in its entities. The preset builds a full definition that you can then change freely.
2. Under **Layout**, add, move and remove blocks, and fill in their fields. Select an `@entity` suggestion to use an entity's state, or enter a Home Assistant template. A list of rows, tiles or buttons can also be one template that renders the list.
3. Under **Buttons**, give each button an action to run, values to remember, and whether it ends the activity.
4. Under **Dynamic Island**, choose what the compact and minimal views show. Without a choice they show the header symbol and the first timer, progress or status.
5. Choose the phones, the timing and, for calendar-based activities, the calendars.
6. Select **Render preview** to see the blocks with current entity values, and any warnings. The preview sends no push.

New definitions start disabled. Enabling and saving one whose condition already matches starts it at once. The **Advanced** section shows the whole definition as JSON, which you can edit or paste. Edits are saved in Home Assistant storage and applied without a restart. Disable an activity to end its current run, or delete it to remove it. YAML activities can be viewed and previewed here; edit those in `configuration.yaml` and use **Reload activities**. Each ID must be unique across both sources.

## Example

```yaml
home_live_activities:
  activities:
    - id: washer
      name: Washing machine
      active: "{{ is_state('sensor.washer_state', 'running') }}"
      accent: teal
      url: /lovelace/laundry
      blocks:
        - type: header
          symbol: washer.fill
          title: Washing machine
          subtitle: "{{ state_attr('sensor.washer_state', 'program') }}"
          status: "{{ 'Paused' if run.get('paused') else 'Washing' }}"
        - type: progress
          value: "{{ states('sensor.washer_progress') }}"
        - type: columns
          items:
            - type: timer
              label: Done in
              end: "{{ states('sensor.washer_end_time') }}"
            - type: rows
              items:
                - {symbol: tornado, label: Spin, value: "{{ states('sensor.washer_spin') }} rpm"}
        - type: buttons
          items:
            - {id: pause, label: Pause, symbol: pause.fill, visible: "{{ not run.get('paused') }}"}
            - {id: stop, label: Stop, symbol: stop.fill, style: destructive}
      compact:
        trailing:
          progress: "{{ states('sensor.washer_progress') }}"
      actions:
        pause:
          action: script.washer_pause
          set: {paused: true}
        stop:
          action: script.washer_stop
          end: true
      dismissal: default

    - id: bins
      name: Bins out tonight
      active: "{{ now().hour >= 15 and events | selectattr('days', 'eq', 1) | list | count > 0 }}"
      calendars:
        - {entity_id: calendar.bio_waste, label: Bio waste, detail: Brown bin, symbol: leaf.fill, color: brown}
        - {entity_id: calendar.paper, label: Paper, detail: Blue bin, symbol: newspaper.fill, color: blue}
      calendar_days: 2
      blocks:
        - {type: header, symbol: trash.fill, title: Bins out tonight}
        - type: tiles
          items: "{{ events | selectattr('days', 'eq', 1) | map(attribute='tile') | list }}"
        - type: buttons
          visible: "{{ not run.get('done') }}"
          items: [{id: done, label: Bins are out, symbol: checkmark, style: prominent}]
      actions:
        done: {set: {done: true}, end: true}
```

After editing, call **Home Live Activities: Reload activities** (`home_live_activities.reload`). **List activities** (`home_live_activities.list_activities`) shows each activity's state, what it sent to each phone, warnings, and the registered phones with their device IDs. Both are admin actions.

## Phones and notifications

The **Live Activities** dashboard lists every registered phone. You can rename a phone there; scripts can then address it by that name. **Send test** delivers a short notification so you can see that the phone receives it.

Call **Home Live Activities: Send notification** (`home_live_activities.send_notification`) from a script or automation:

```yaml
action: home_live_activities.send_notification
data:
  device_id: Kitchen iPhone
  title: Washing machine
  message: Ready to unload
  url: /lovelace/laundry
  tag: washer-done
```

`device_id` can be a phone name, a device ID, a list of either, or `all`. Optional fields are `subtitle`, `sound`, `interruption_level` (`active` or `passive`), `group`, `tag` and `url`. A path in `url` opens on the Home Assistant that sent the notification. The phone must allow notifications in iOS and have reported its notification token. The action returns each phone's result. APNs acceptance is not proof that the phone displayed the notification.

The iPhone app asks for notification permission and uploads its device token after registration. Older app builds show **App update needed** until they are updated.

## Activity fields

| Field | Default | Meaning |
| --- | --- | --- |
| `id` | required | Lowercase identifier, up to 32 characters. Part of each activity key and sent to the phone as its template name. |
| `name` | `id` | Shown in the app's server screen and the dashboard. |
| `enabled` | `true` | `false` ends a running activity and starts nothing. |
| `devices` | `all` | `all` means every registered phone whose app can draw layout version 2. Or a list of device IDs from `list_activities`. |
| `active` | required | While it renders true (`true`, `on`, `yes`, a non-zero number), the activity runs. |
| `accent` | `blue` | The default colour of symbols, progress and buttons. |
| `url` | none | Opened when the activity is tapped: a path on this Home Assistant such as `/lovelace/laundry`, or an `https://` or `homeassistant://` link. |
| `blocks` | required | Up to 8 blocks, top to bottom. |
| `compact` | none | The Dynamic Island's `leading`, `trailing` and `minimal` glances. |
| `actions` | none | What each button does, by button ID. |
| `calendars`, `calendar_days` | none, `7` | Up to 12 calendars read into the `events` variable, looking 1 to 31 days ahead. |
| `max_hours` | `8` | 0.25 to 8. Apple ends Live Activities after eight hours. |
| `min_update_seconds` | `30` | 10 to 3600. Changes inside this interval are held and sent together when it passes. A button press is shown at once. |
| `dismissal` | `immediate` | `default` leaves the final state on the Lock Screen for up to four hours. |

## Blocks

Every value can be a Home Assistant template, rendered again whenever an entity it reads changes. Any block or item can also have `visible`, a template that hides it while it renders false; the phone never sees it.

| Block | Fields |
| --- | --- |
| `header` | `symbol`, `title` (60), `subtitle` (80), `status` (24, at the top right), `color` |
| `text` | `text` (160), `style` (`title`, `headline`, `body`, `caption`), `color`, `align` (`leading`, `center`, `trailing`) |
| `progress` | `value` as a percentage from 0 to 100, `label`, `text` (shown instead of the percentage), `color`, `style` (`bar`, `ring`) |
| `timer` | `end`, `start`, `up` (count up instead of down), `label`, `color`. The timer ticks on the phone, so it needs no pushes. Times can be ISO, a Unix timestamp, or a local time without offset. |
| `rows` | `items`: up to 6 of `label`, `value` (40 each), `symbol`, `color` |
| `tiles` | `items`: up to 4 of `title`, `subtitle`, `symbol`, `color` |
| `buttons` | `items`: up to 3 of `id`, `label`, `symbol`, `color`, `style` (`normal`, `prominent`, `destructive`) |
| `columns` | `items`: up to 3 `header`, `text`, `progress`, `timer` or `rows` blocks side by side |
| `divider` | none |

A glance under `compact` has one of `symbol`, `text` (12), `progress` or `timer`, and an optional `color`.

Colours are `blue`, `teal`, `green`, `yellow`, `orange`, `red`, `pink`, `purple`, `indigo`, `gray`, `brown`, `black`, `white`, `primary`, `secondary` or `#RRGGBB`. Named colours are tuned for contrast in light and dark mode. Symbols are [SF Symbol](https://developer.apple.com/sf-symbols/) names; one the phone does not have is replaced by a generic symbol.

## Template variables

- `run`: values that buttons remembered during this run, through `set`. Empty when a run starts.
- `events`: upcoming events from `calendars`. Each has `label`, `detail`, `symbol` and `color` from its calendar, `summary`, `date`, `days` (0 today, 1 tomorrow), `all_day`, `start`, `time`, and ready-made `tile` and `row` items.

## Buttons

When a button is tapped on the Lock Screen, the phone sends only which button it was. Home Assistant then, in order:

1. calls `action` with `data` as the phone's owner, if the button has one, and waits up to 15 seconds;
2. stores the values in `set` (up to 16) in `run`;
3. ends the activity if `end` is true, or sends the new content at once.

A press is run once even if the phone retries it. The phone shows a spinner on the button meanwhile, and a short message if Home Assistant cannot be reached or the action fails. Only the person who registered the phone can press its buttons, and only a button its current content shows.

## How it behaves

- **Runs.** Each period in which `active` is true is one run, with the key `custom:<id>:<UTC start>`. When `active` turns false, the activity ends with the content rendered at that moment, so a final "Done" state can stay on screen. The next run starts a new activity.
- **Ended early.** An activity ended by a button, dismissed on the phone, or one that reached `max_hours` stays ended until the next run.
- **Bad values.** A template that fails or renders `unknown`, `unavailable` or an invalid value drops only that field, item or block, and `list_activities` and the preview list it as a warning. If nothing is left, the activity shows a header with its name. Content that would exceed Apple's 4 KB limit loses its last blocks. An `active` template that cannot be rendered leaves a running activity as it is and starts nothing.
- **Startup.** Templates are tracked only once Home Assistant has started, so entities that are still unavailable during startup cannot end a running activity. Each run is stored, so a restart continues the same activity.
- **Pushes.** Unchanged content sends nothing. A timer end that moves by less than 30 seconds is not a change. Starts and ends are sent at once. Updates are spaced by `min_update_seconds` and use APNs priority 5.
- **Invalid configuration.** A reload with an error changes nothing: the loaded activities keep running, and the action names the activity and field to fix.
- **Older apps.** The app reports the layout version it can draw when it registers. A phone with an older build is left out of `all`. Listed by ID, it shows `not_supported_by_app` until the app is updated, and the activity starts then.
- **Earlier waste reminders.** A waste reminder configured with an earlier version becomes a `waste` dashboard activity, built from the waste collection preset with the same calendars, times and phone. Edit it like any other.

## What needs an app release

The blocks are drawn by code compiled into the widget extension, and Apple does not let it load new UI or code. Only these need an app update:

- a new kind of block, such as a chart, or a new field on a block;
- custom images: the app has SF Symbols only, and Live Activities cannot load network images.

A new block raises `ActivityView.layoutVersion` in the app and `LAYOUT_VERSION` in [`core/view.py`](../custom_components/home_live_activities/core/view.py). The app ignores fields and skips blocks it does not know, so a newer integration cannot break an older app.

## Test a print with the app in the background

In an approved Home Assistant test instance, create a **3D print** activity from its preset. Choose the printer's status and progress entities, and set **Phones** to the TestFlight iPhone. Configure the provider for production APNs, then sign in once on the TestFlight iPhone and confirm registration in the server's Live Activities section. Return to the Home Screen, lock the iPhone, and use an approved test print or test entities to trigger the transition into `printing`. Check that the activity appears, updates as progress changes, that its buttons run the chosen scripts, and that it ends when the printer leaves `printing`. Repeat separately after swiping the app away from the app switcher. Record what the phone displays and the provider result. [Remote delivery setup](remote-live-activities.md)

## Tests

- `python3 -m unittest discover -s Tests/homeassistant` includes [`test_custom_activities.py`](../Tests/homeassistant/test_custom_activities.py), which covers definitions, rendering fallbacks, calendars, buttons, throttling, runs, presets and older apps.
- [`run_custom_smoke.py`](../Tests/homeassistant/run_custom_smoke.py) runs a YAML activity with buttons and a dashboard activity through HA Core, the integration and the fixture provider in a network-disabled container. Its docstring has the command.
- The iOS tests decode the published [`examples/apns/custom-*.json`](../examples/apns) payloads, check that unknown blocks are skipped, and check press retries.
